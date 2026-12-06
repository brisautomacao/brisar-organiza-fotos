"""
MCP server for the organizar-fotos pipeline.

Exposes each pipeline stage as a tool so any MCP client (Claude Code, the brisar agent) can drive
the same layers the CLI does, without re-implementing them. The rules in the skill still apply:
  - originals are never moved, renamed or deleted
  - `aplicar` copies only when `confirmar=True`, and defaults to a dry run
  - the server never writes a human label or a validation row by itself

stdout belongs to the MCP protocol. Every pipeline print goes to stderr.

Run:  python mcp_server.py            (stdio transport)
"""
import contextlib
import csv
import io
import sys
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from deterministico import ingestao, cartelas, aplicar, visao
from deterministico.comum import (pasta_trabalho, le_csv, escreve_csv, le_classificacao,
                                  CAMPOS_CLASSIFICACAO, ORIGENS)
from treino import propaga, avalia
from treino.estado import liberado

mcp = FastMCP("organizar-fotos")


def _origem(pasta):
    return Path(pasta).expanduser().resolve()


@contextlib.contextmanager
def _sem_stdout():
    """pipeline prints go to stderr so the MCP stdio stream stays clean"""
    with contextlib.redirect_stdout(sys.stderr):
        yield


def _capturado(fn, *args, **kwargs):
    """roda uma etapa e devolve o texto que ela imprimiria, sem tocar no stdout do protocolo"""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        resultado = fn(*args, **kwargs)
    return buf.getvalue().strip(), resultado


@mcp.tool()
def status(pasta: str) -> dict:
    """Resumo do estado de uma organização: contagem de rótulos por origem, fila e liberação."""
    origem = _origem(pasta)
    trabalho = pasta_trabalho(origem)
    if not trabalho.exists():
        return {"erro": f"Ainda não existe organização em {trabalho}. Rode ingerir primeiro."}
    fotos = le_csv(trabalho / "fotos.csv")
    rotulos = le_classificacao(trabalho)
    por_origem = {}
    for r in rotulos.values():
        por_origem[r["origem"]] = por_origem.get(r["origem"], 0) + 1
    validacao = le_csv(trabalho / "validacao.csv")
    pendentes = [v["id"] for v in validacao if not (v.get("pasta_correta") or "").strip()]
    return {
        "pasta_trabalho": str(trabalho),
        "fotos": sum(1 for f in fotos if f["tipo"] == "foto"),
        "videos": sum(1 for f in fotos if f["tipo"] == "video"),
        "rotulos_por_origem": por_origem,
        "sugestoes_liberadas": liberado(trabalho),
        "amostras_aguardando_humano": len(pendentes),
        "ids_aguardando_humano": pendentes[:50],
    }


@mcp.tool()
def ingerir(pasta: str, teste: int = 0, sem_cidade: bool = False) -> str:
    """Etapa determinística: lê a pasta de fotos e gera fotos.csv. Nunca altera os originais."""
    with _sem_stdout():
        texto, _ = _capturado(ingestao.ingerir, str(_origem(pasta)), teste=teste, sem_cidade=sem_cidade)
    return texto


@mcp.tool()
def cartelas_gerar(pasta: str) -> str:
    """Etapa determinística: desenha as cartelas de 16 miniaturas das fotos ainda sem rótulo."""
    texto, _ = _capturado(cartelas.monta, _origem(pasta))
    return texto


@mcp.tool()
def visao_gerar(pasta: str) -> dict:
    """Etapa determinística: escreve visao.json, o retrato que visual/orbitas.html lê (abrir e carregar o arquivo)."""
    _, (caminho, dados) = _capturado(visao.exporta, pasta_trabalho(_origem(pasta)))
    return {"caminho": str(caminho), "total": dados["total"], "pastas": len(dados["pastas"]),
            "sugestoes_liberadas": dados["sugestoes_liberadas"]}


@mcp.tool()
def rotular(pasta: str, rotulos: list[dict], origem: str) -> str:
    """
    Grava rótulos em classificacao.csv. `rotulos` é uma lista de {"id", "pasta", "tags"?}.
    `origem` é "llm" (rótulo do agente) ou "humano" (somente quando o usuário ditou a pasta).
    Não sobrescreve rótulos humanos existentes.
    """
    if origem not in ORIGENS - {"auto"}:
        return "origem deve ser 'llm' ou 'humano'"
    trabalho = pasta_trabalho(_origem(pasta))
    atuais = le_csv(trabalho / "classificacao.csv")
    com_humano = {str(l["id"]) for l in atuais if l.get("origem") == "humano"}
    novas, puladas = [], []
    for r in rotulos:
        if str(r["id"]) in com_humano:
            puladas.append(str(r["id"]))
            continue
        novas.append({"id": r["id"], "pasta": r["pasta"].strip(), "tags": r.get("tags", ""),
                      "origem": origem, "confianca": r.get("confianca", "1")})
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO, atuais + novas)
    msg = f"{len(novas)} rótulos gravados como '{origem}'."
    if puladas:
        msg += f" {len(puladas)} ignorados (já têm rótulo humano): {', '.join(puladas[:20])}"
    return msg


@mcp.tool()
def treinar(pasta: str) -> str:
    """Camada de treino: propaga rótulos por vizinhança visual e monta a amostra de validação."""
    texto, _ = _capturado(propaga.propaga, pasta_trabalho(_origem(pasta)))
    return texto


@mcp.tool()
def avaliar(pasta: str) -> str:
    """Camada de treino: confere a amostra preenchida por um humano e recalcula a liberação."""
    texto, _ = _capturado(avalia.avalia, pasta_trabalho(_origem(pasta)))
    return texto


@mcp.tool()
def aplicar_organizacao(pasta: str, confirmar: bool = False, por_ano: bool = False,
                        por_mes: bool = False, por_lugar: bool = False) -> str:
    """
    Etapa determinística: copia as fotos para "Fotos organizadas".
    Sem `confirmar=True` é só uma simulação. Só use confirmar=True depois de o usuário ter
    aprovado a simulação.
    """
    trabalho = pasta_trabalho(_origem(pasta))
    texto, _ = _capturado(aplicar.aplica, trabalho, simular=not confirmar,
                          por_ano=por_ano, por_mes=por_mes, por_lugar=por_lugar)
    return texto


@mcp.tool()
def pontuar(pasta: str) -> str:
    """Etapa de sinais: nitidez, rosto e placa por modelo local (ONNX). Grava scores.csv; retomável. Precisa dos modelos em scores/modelos/."""
    from scores import sinais  # numpy e onnxruntime só quando a etapa é chamada
    texto, _ = _capturado(sinais.pontuar, pasta_trabalho(_origem(pasta)))
    return texto


if __name__ == "__main__":
    mcp.run()

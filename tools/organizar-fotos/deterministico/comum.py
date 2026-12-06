"""
Contrato entre as camadas. Arquivos são a única forma de uma camada falar com outra.

Camadas:
  deterministico/  código puro: lê, copia, gera cartelas. Não usa LLM nem rede.
  scores/          sinais por modelo local (ONNX): rosto, placa, nitidez. Não usa LLM.
  llm/             leitura visual por modelo de linguagem. Único lugar que pode usar LLM.
  treino/          aprende com rótulos humanos e valida por amostragem. Não usa LLM.

Quem escreve classificacao.csv: humano, llm ou (depois de validado) treino.
Automação nunca sobrescreve uma linha com origem "humano".
"""
import csv
from pathlib import Path

FOTOS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".tif", ".tiff", ".bmp"}
VIDEOS = {".mov", ".mp4", ".m4v", ".avi", ".3gp", ".mkv", ".webm"}

# fotos.csv: tudo que a ingestão encontrou. "visual" é o hash de percepção (64 bits, hex).
CAMPOS_FOTOS = ["id", "arquivo", "data", "tipo", "duplicada_de", "parecida_com", "cartela",
                "camera", "largura", "altura", "lat", "lon", "grupo", "cidade", "pais", "visual"]

# classificacao.csv: rótulo final por foto. origem diz quem decidiu.
CAMPOS_CLASSIFICACAO = ["id", "pasta", "tags", "origem", "confianca"]
ORIGENS = {"humano", "llm", "auto"}

# sugestoes.csv: o que o treino propõe. Só vira rótulo se a camada de validação liberar.
CAMPOS_SUGESTOES = ["id", "pasta", "origem", "confianca", "vizinhos"]


def pasta_trabalho(origem):
    """pasta 'organizar-fotos' ao lado da pasta de fotos"""
    return Path(origem).parent / "organizar-fotos"


def le_csv(caminho):
    if not Path(caminho).exists():
        return []
    with open(caminho, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def escreve_csv(caminho, campos, linhas):
    with open(caminho, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        w.writerows(linhas)


def le_classificacao(trabalho):
    """id -> linha de classificacao.csv. Linhas antigas (sem origem) foram feitas pelo Claude: viram 'llm'."""
    saida = {}
    for l in le_csv(Path(trabalho) / "classificacao.csv"):
        if not (l.get("id") and l.get("pasta")):
            continue
        l["origem"] = (l.get("origem") or "llm").strip()
        saida[str(l["id"]).strip()] = l
    return saida

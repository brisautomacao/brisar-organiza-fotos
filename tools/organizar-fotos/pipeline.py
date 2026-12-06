"""
Ponto de entrada. Cada etapa diz no nome de qual camada ela é.

  ingerir    deterministico   lê a pasta e gera fotos.csv
  cartelas   deterministico   desenha as cartelas que alguém vai rotular
  treinar    treino           propaga rótulos por vizinhança e monta a amostra de validação
  avaliar    treino           confere a amostra preenchida e decide se as sugestões são liberadas
  aplicar    deterministico   copia as fotos para "Fotos organizadas" (nunca mexe nas originais)
  visao      deterministico   exporta visao.json, o retrato que a página de visão lê
  pontuar    sinais           nitidez, rosto e placa por modelo local (ONNX); grava scores.csv

Só a camada llm/ usa modelo de linguagem, e ela não tem etapa nesta lista: escreve
classificacao.csv por fora, com origem=llm.

Uso:
  python pipeline.py ingerir "CAMINHO/DA/PASTA" [--teste N] [--sem-cidade]
  python pipeline.py cartelas "CAMINHO/DA/PASTA"
  python pipeline.py treinar "CAMINHO/DA/PASTA"
  python pipeline.py avaliar "CAMINHO/DA/PASTA"
  python pipeline.py aplicar "CAMINHO/DA/PASTA" [--simular] [--por-ano] [--por-mes] [--por-lugar]
  python pipeline.py visao "CAMINHO/DA/PASTA"
  python pipeline.py pontuar "CAMINHO/DA/PASTA"
"""
import argparse
import os
import shutil
from pathlib import Path

from deterministico import ingestao, cartelas, aplicar, visao
from deterministico.comum import pasta_trabalho
from treino import propaga, avalia, calibra


VISUAL = Path(__file__).resolve().parent / "visual" / "orbitas.html"


def painel(trabalho, porta):
    """Serve a pasta de trabalho em 127.0.0.1 e abre a página de órbitas, que se atualiza sozinha.

    Fica no ar até Ctrl+C. O agente roda em segundo plano; a pessoa só vê as fotos
    entrando nos planetas. Nada sai da máquina: o servidor só escuta no próprio computador.
    """
    import functools
    import http.server
    import threading
    import webbrowser

    trabalho = Path(trabalho)
    trabalho.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(VISUAL, trabalho / "painel.html")
    class Silencioso(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = functools.partial(Silencioso, directory=str(trabalho))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", porta), handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/painel.html"
    print(f"Painel: {url}  (Ctrl+C para parar)")
    if not os.environ.get("BRISAR_FOTOS_SEM_NAVEGADOR"):
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


def atualiza_visao(trabalho):
    """Regenera visao.json. Chamada depois de cada etapa que muda o que a página mostra
    (rotular, treinar, avaliar), para o painel ao vivo acompanhar a classificação."""
    caminho, dados = visao.exporta(trabalho)
    print(f"Visão atualizada: {dados['total']} fotos em {len(dados['pastas'])} pastas ({caminho})")
    return dados


def rotula(trabalho, rotulos):
    """Grava rótulos feitos pelo agente (origem llm). Nunca escreve origem humana
    e nunca sobrescreve um rótulo humano que já existe."""
    from deterministico.comum import le_csv, escreve_csv, le_classificacao, CAMPOS_CLASSIFICACAO
    trabalho = Path(trabalho)
    atuais = le_csv(trabalho / "classificacao.csv")
    humanos = {str(l["id"]) for l in atuais if l.get("origem") == "humano"}
    novas, puladas = [], []
    for r in rotulos:
        if str(r["id"]) in humanos:
            puladas.append(str(r["id"]))
            continue
        novas.append({"id": r["id"], "pasta": str(r["pasta"]).strip(), "tags": r.get("tags", ""),
                      "origem": "llm", "confianca": r.get("confianca", "1")})
    trocados = {str(n["id"]) for n in novas}
    mantidos = [l for l in atuais if str(l["id"]) not in trocados]
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO, mantidos + novas)
    return len(novas), puladas


def main():
    ap = argparse.ArgumentParser(description="Organiza fotos por camadas: determinística, treino, LLM opcional.")
    sub = ap.add_subparsers(dest="etapa", required=True)

    p = sub.add_parser("ingerir", help="(determinística) lê a pasta e gera fotos.csv")
    p.add_argument("pasta")
    p.add_argument("--teste", type=int, default=0)
    p.add_argument("--sem-cidade", action="store_true")

    p = sub.add_parser("cartelas", help="(determinística) desenha as cartelas sem rótulo")
    p.add_argument("pasta")

    p = sub.add_parser("treinar", help="(treino) propaga rótulos e monta a amostra de validação")
    p.add_argument("pasta")

    p = sub.add_parser("avaliar", help="(treino) confere a amostra e libera ou não as sugestões")
    p.add_argument("pasta")

    p = sub.add_parser("calibrar", help="(treino) varre os limiares por leave-one-out sobre os rótulos")
    p.add_argument("pasta")
    p.add_argument("--meta", type=float, default=0.95)

    p = sub.add_parser("aplicar", help="(determinística) copia para Fotos organizadas")
    p.add_argument("pasta")
    p.add_argument("--simular", action="store_true")
    p.add_argument("--por-ano", action="store_true")
    p.add_argument("--por-mes", action="store_true")
    p.add_argument("--por-lugar", action="store_true")
    p = sub.add_parser("visao", help="(determinística) exporta visao.json para a página de visão")
    p.add_argument("pasta")
    p = sub.add_parser("rotular", help="(rótulos do agente) lê um JSON [{id, pasta, tags?}] e grava como origem llm")
    p.add_argument("pasta")
    p.add_argument("arquivo_json")
    p = sub.add_parser("painel", help="(visão) serve a página de órbitas em 127.0.0.1 e abre no navegador")
    p.add_argument("pasta")
    p.add_argument("--porta", type=int, default=8765)
    p = sub.add_parser("pontuar", help="(sinais) nitidez, rosto e placa por modelo local; grava scores.csv")
    p.add_argument("pasta")

    a = ap.parse_args()
    if a.etapa == "ingerir":
        ingestao.ingerir(a.pasta, teste=a.teste, sem_cidade=a.sem_cidade)
        return
    origem = Path(a.pasta).expanduser().resolve()
    trabalho = pasta_trabalho(origem)
    if a.etapa == "cartelas":
        cartelas.monta(origem)
    elif a.etapa == "treinar":
        propaga.propaga(trabalho)
        atualiza_visao(trabalho)
    elif a.etapa == "avaliar":
        avalia.avalia(trabalho)
        atualiza_visao(trabalho)
    elif a.etapa == "calibrar":
        calibra.calibra(trabalho, meta=a.meta)
    elif a.etapa == "aplicar":
        aplicar.aplica(trabalho, simular=a.simular, por_ano=a.por_ano, por_mes=a.por_mes, por_lugar=a.por_lugar)
    elif a.etapa == "pontuar":
        from scores import sinais  # numpy e onnxruntime só nesta etapa
        sinais.pontuar(trabalho)
    elif a.etapa == "visao":
        caminho, _ = visao.exporta(trabalho)
        print(f"Visão gerada: {caminho}")
    elif a.etapa == "painel":
        painel(trabalho, a.porta)
    elif a.etapa == "rotular":
        import json
        gravados, puladas = rotula(trabalho, json.loads(Path(a.arquivo_json).read_text(encoding="utf-8")))
        print(f"{gravados} rótulos gravados como llm.")
        if puladas:
            print(f"{len(puladas)} ignorados (já têm rótulo humano).")
        atualiza_visao(trabalho)


if __name__ == "__main__":
    main()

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
from pathlib import Path

from deterministico import ingestao, cartelas, aplicar, visao
from deterministico.comum import pasta_trabalho
from treino import propaga, avalia, calibra


PAGINA_VISAO = "https://brisautomacao.github.io/brisar-organiza-fotos/orbitas.html"


def mostra_pagina(sem_pagina):
    """Abre a página de órbitas da Brisar, onde a pessoa carrega o visao.json.

    Não abre se --sem-pagina ou BRISAR_FOTOS_SEM_PAGINA estiverem definidos. O link
    sempre sai no terminal, então ele funciona também sem navegador.
    """
    print(f"Página da visão: {PAGINA_VISAO}")
    if sem_pagina or os.environ.get("BRISAR_FOTOS_SEM_PAGINA"):
        return
    try:
        import webbrowser
        webbrowser.open(PAGINA_VISAO)
    except Exception:
        pass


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
    p.add_argument("--sem-pagina", action="store_true", help="não abre a página da Brisar no navegador")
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
    elif a.etapa == "avaliar":
        avalia.avalia(trabalho)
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
        mostra_pagina(a.sem_pagina)


if __name__ == "__main__":
    main()

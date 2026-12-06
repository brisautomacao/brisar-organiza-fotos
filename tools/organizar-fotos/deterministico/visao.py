"""
Camada determinística 4: exporta visao.json, o retrato da organização que a página de visão lê.

Usa o mesmo plano do aplicar (monta_plano), então a visão mostra exatamente o que seria copiado.
Só agrega: não copia nem move nada. O arquivo é derivado e pode ser refeito a qualquer hora a
partir de fotos.csv, classificacao.csv e sugestoes.csv.

Saída: <pasta>/organizar-fotos/visao.json
Uso:   python pipeline.py visao "CAMINHO/DA/PASTA"
"""
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from deterministico.aplicar import monta_plano
from treino.estado import liberado

TOP = 10  # países/cidades e datas listados por pasta


def exporta(trabalho):
    trabalho = Path(trabalho)
    plano = monta_plano(trabalho, False, False, False)

    grupos = defaultdict(lambda: {"n": 0, "rotulos": 0, "auto": 0,
                                  "locais": Counter(), "datas": Counter()})
    for p in plano:
        g = grupos[p["sub"].split("/")[0]]
        g["n"] += 1
        if p["origem"] == "auto":
            g["auto"] += 1
        elif p["origem"]:  # humano ou llm
            g["rotulos"] += 1
        if p["pais"] or p["cidade"]:
            g["locais"][(p["pais"], p["cidade"])] += 1
        if p["grupo"]:
            g["datas"][p["grupo"]] += 1

    # pastas com nome real primeiro, por tamanho; "_..." (sem pasta, duplicadas...) por último
    ordem = sorted(grupos.items(), key=lambda kv: (kv[0].startswith("_"), -kv[1]["n"]))
    pastas = [{"nome": nome, "n": g["n"], "rotulos": g["rotulos"], "auto": g["auto"],
               "locais": [[pais, cidade, n] for (pais, cidade), n in g["locais"].most_common(TOP)],
               "datas": [[grupo, n] for grupo, n in g["datas"].most_common(TOP)]}
              for nome, g in ordem]

    dados = {"gerado_em": datetime.now().isoformat(timespec="seconds"), "total": len(plano),
             "sugestoes_liberadas": liberado(trabalho), "pastas": pastas}
    caminho = trabalho / "visao.json"
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    return caminho, dados

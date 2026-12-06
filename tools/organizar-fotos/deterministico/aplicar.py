"""
Camada determinística 3: copia as fotos para "Fotos organizadas", na pasta que cada rótulo indica.

As originais não são tocadas: nada é apagado, nada é movido.
Rótulos vêm de classificacao.csv (humano, llm). Sugestões do treino entram só se a camada de
validação liberou (treino/estado.json) e a confiança passa do limiar.

Uso: python pipeline.py aplicar "CAMINHO/DA/PASTA" [--simular] [--por-ano] [--por-mes] [--por-lugar]
"""
import shutil
from collections import Counter, defaultdict
from pathlib import Path

from deterministico.comum import pasta_trabalho, le_csv, le_classificacao, escreve_csv
from treino.estado import sugestoes_liberadas


def limpa_pasta(nome):
    nome = "".join(ch for ch in str(nome).strip() if ch not in '<>:"/\\|?*').strip(" .")
    return nome or "_Sem pasta"


def nome_livre(destino):
    if not destino.exists():
        return destino
    n = 2
    while True:
        c = destino.with_name(f"{destino.stem} ({n}){destino.suffix}")
        if not c.exists():
            return c
        n += 1


def sub_pasta(pasta, f, por_ano, por_mes, por_lugar):
    """pasta/ano/mês/lugar, só o que foi pedido"""
    partes = [pasta]
    data = f.get("data", "")
    if data and not pasta.startswith("_"):
        if por_ano:
            partes.append(data[:4])
        if por_mes:
            partes.append(data[:7])
    if por_lugar and f.get("grupo") and not pasta.startswith("_"):
        partes.append(limpa_pasta(f["grupo"]))
    return "/".join(partes)


def monta_plano(trabalho, por_ano, por_mes, por_lugar):
    fotos = le_csv(trabalho / "fotos.csv")
    rotulos = le_classificacao(trabalho)
    sugeridos = sugestoes_liberadas(trabalho)  # vazio enquanto a validação não liberou
    plano = []
    for f in fotos:
        tipo, tags, origem = f["tipo"], "", ""
        if tipo == "foto":
            r = rotulos.get(str(f["id"]))
            if r is None and str(f["id"]) in sugeridos:
                r = sugeridos[str(f["id"])]
            pasta = limpa_pasta(r["pasta"]) if r else "_Sem pasta"
            tags = (r or {}).get("tags", "")
            origem = (r or {}).get("origem", "")
        elif tipo == "duplicada":
            pasta = "_Duplicadas"
        elif tipo == "video":
            pasta = "Vídeos"
        else:
            pasta = "_Não abriram"
        plano.append({"arq": f["arquivo"], "sub": sub_pasta(pasta, f, por_ano, por_mes, por_lugar),
                      "tags": tags, "origem": origem, "data": f.get("data", ""), "id": f.get("id", ""),
                      "par": f.get("parecida_com", ""), "grupo": f.get("grupo", ""),
                      "cidade": f.get("cidade", ""), "pais": f.get("pais", "")})
    return plano


def aplica(trabalho, simular=False, por_ano=False, por_mes=False, por_lugar=False):
    origem = Path((trabalho / "origem.txt").read_text(encoding="utf-8").strip())
    destino_raiz = origem.parent / "Fotos organizadas"
    plano = monta_plano(trabalho, por_ano, por_mes, por_lugar)

    contagem = Counter(p["sub"].split("/")[0] for p in plano)
    print(f"{'SIMULAÇÃO, nada foi copiado' if simular else 'Copiando'}: {len(plano)} arquivos")
    for pasta, n in sorted(contagem.items(), key=lambda x: (x[0].startswith("_"), -x[1])):
        print(f"  {pasta:<28} {n}")
    if simular:
        print(f"\nQuando aprovar, rode sem --simular. Vai criar: {destino_raiz}")
        return

    novos = []
    for p in plano:
        src = origem / p["arq"]
        pasta = destino_raiz / p["sub"]
        pasta.mkdir(parents=True, exist_ok=True)
        alvo = pasta / src.name
        if alvo.exists() and alvo.stat().st_size == src.stat().st_size:
            novos.append((alvo, p))  # já copiada numa rodada anterior
            continue
        alvo = nome_livre(alvo)
        shutil.copy2(src, alvo)  # copy2 mantém a data original
        novos.append((alvo, p))

    escreve_csv(destino_raiz / "tags.csv", ["arquivo", "pasta", "tags", "data", "grupo", "cidade"],
                [{"arquivo": str(a.relative_to(destino_raiz)), "pasta": p["sub"], "tags": p["tags"],
                  "data": p["data"], "grupo": p["grupo"], "cidade": p["cidade"]} for a, p in novos])
    _relatorio(destino_raiz, origem, contagem, novos)
    print(f"\nPronto. Tudo copiado pra {destino_raiz}")
    print("As suas fotos originais continuam exatamente onde estavam.")


def _relatorio(destino_raiz, origem, contagem, novos):
    todas_tags = Counter(t.strip() for _, p in novos for t in p["tags"].split(",") if t.strip())
    grupos = defaultdict(list)
    por_id = {p["id"]: a for a, p in novos if p["id"]}
    for alvo, p in novos:
        if p["par"]:
            grupos[p["par"]].append(alvo)
    lugares = defaultdict(lambda: [0, ""])
    for _, p in novos:
        if p["grupo"] and not p["sub"].startswith("_"):
            lugares[p["grupo"]][0] += 1
            lugares[p["grupo"]][1] = lugares[p["grupo"]][1] or p["cidade"]

    with open(destino_raiz / "RELATORIO.md", "w", encoding="utf-8") as f:
        f.write("# Relatório da organização\n\n")
        f.write(f"Pasta original (intocada): {origem}\n\n## Quantas fotos foram pra cada pasta\n\n")
        for pasta, n in sorted(contagem.items(), key=lambda x: -x[1]):
            f.write(f"- {pasta}: {n}\n")
        f.write("\n## Dias e lugares\n\n")
        if lugares:
            for grupo, (n, cidade) in sorted(lugares.items()):
                extra = f" ({cidade})" if cidade else ""
                f.write(f"- {grupo}{extra}: {n}\n")
        else:
            f.write("Nenhuma foto com localização. Os grupos saem só pela data.\n")
        f.write("\n## Tags que mais aparecem\n\n")
        for t, n in todas_tags.most_common(30):
            f.write(f"- {t}: {n}\n")
        f.write(f"\n## Fotos quase iguais (tiradas em sequência): {len(grupos)} grupos\n\n")
        for ref, outras in list(grupos.items())[:300]:
            base = por_id.get(ref)
            f.write(f"- {base.relative_to(destino_raiz) if base else ref}: "
                    + ", ".join(str(o.relative_to(destino_raiz)) for o in outras) + "\n")

"""
Calibração dos limiares de propagação, por leave-one-out sobre os rótulos humanos.

Para cada foto rotulada: esconde o rótulo, usa as outras como semente, aplica a mesma regra
de treino/propaga.py e compara com o rótulo escondido. Varre um grid de parâmetros e mostra a
cobertura (fração de fotos que ganhariam sugestão) e a acurácia sobre elas.

Só lê: os originais não são tocados, e o hash visual é guardado em cache na pasta de trabalho.

Uso: python pipeline.py calibrar "CAMINHO/DA/PASTA" [--meta 0.95]
"""
import json
from pathlib import Path

from deterministico.comum import le_csv, le_classificacao
from deterministico.ingestao import impressao_visual, Image, ImageOps
from treino.propaga import decide, MIN_VIZINHOS

DISTANCIAS = range(2, 21)
VIZINHOS = (3, 5, 7, 9)
CONSENSOS = (0.6, 0.7, 0.8, 0.9, 1.0)


def hashes_rotulados(trabalho, origem):
    """id -> hash visual, para as fotos rotuladas. Usa cache em calibracao/visual.json."""
    cache_path = trabalho / "calibracao" / "visual.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    rotulos = le_classificacao(trabalho)
    fotos = {str(f["id"]): f for f in le_csv(trabalho / "fotos.csv") if f["tipo"] == "foto"}
    saida = {}
    for id_, _ in rotulos.items():
        if id_ not in fotos:
            continue
        if id_ not in cache:
            with Image.open(origem / fotos[id_]["arquivo"]) as img:
                img = ImageOps.exif_transpose(img).convert("RGB")
                cache[id_] = f"{impressao_visual(img):016x}"
        saida[id_] = int(cache[id_], 16)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(cache), encoding="utf-8")
    return saida, rotulos


def calibra(trabalho, meta=0.95):
    trabalho = Path(trabalho)
    origem = Path((trabalho / "origem.txt").read_text(encoding="utf-8").strip())
    hashes, rotulos = hashes_rotulados(trabalho, origem)
    ids = [i for i in hashes]
    pastas = {i: rotulos[i]["pasta"] for i in ids}
    print(f"Fotos rotuladas com hash: {len(ids)}")

    # para cada foto: vizinhos (distância, pasta) das outras rotuladas, já ordenados
    vizinhos = {}
    for i in ids:
        vizinhos[i] = sorted((bin(hashes[i] ^ hashes[j]).count("1"), pastas[j]) for j in ids if j != i)

    base = max((sum(1 for i in ids if pastas[i] == p) for p in set(pastas.values())), default=0) / len(ids)
    print(f"Linha de base (chutar a pasta mais comum): {base:.1%}")

    resultados = []
    for dist in DISTANCIAS:
        for k in VIZINHOS:
            for cons in CONSENSOS:
                decididas = acertos = 0
                for i in ids:
                    perto = [v for v in vizinhos[i] if v[0] <= dist][:k]
                    d = decide(perto, k=k, min_viz=MIN_VIZINHOS, consenso_min=cons)
                    if d is None:
                        continue
                    decididas += 1
                    acertos += d[0] == pastas[i]
                if decididas:
                    resultados.append({"dist": dist, "k": k, "consenso": cons,
                                       "cobertura": decididas / len(ids),
                                       "acuracia": acertos / decididas})

    aprovados = [r for r in resultados if r["acuracia"] >= meta]
    print(f"\nConfigurações com acurácia >= {meta:.0%}: {len(aprovados)} de {len(resultados)}")
    print(f"{'dist':>4} {'k':>3} {'consenso':>8} {'cobertura':>10} {'acurácia':>9}")
    for r in sorted(aprovados, key=lambda r: (-r["cobertura"], -r["acuracia"]))[:10]:
        print(f"{r['dist']:>4} {r['k']:>3} {r['consenso']:>8.1f} {r['cobertura']:>10.1%} {r['acuracia']:>9.1%}")
    if not aprovados:
        print("Nenhuma configuração atingiu a meta. Melhores por acurácia:")
        for r in sorted(resultados, key=lambda r: -r["acuracia"])[:5]:
            print(f"  dist={r['dist']} k={r['k']} consenso={r['consenso']} cobertura={r['cobertura']:.1%} acurácia={r['acuracia']:.1%}")
    return resultados

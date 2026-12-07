"""
Camada determinística 5: exporta catalogo.json, o mapa da coleção que a pessoa
pode entregar para a própria IA.

É um arquivo único e legível por máquina: cada foto e vídeo com onde está
(arquivo relativo + base absoluta), onde vai (pasta, origem do rótulo, confiança)
e o que sabemos dele (data, cidade, país, câmera, tamanho, GPS, duplicidade).
Com o catálogo em mãos, a IA da pessoa entende a coleção inteira sem que
nenhum arquivo precise ser movido.

Usa o mesmo plano do aplicar (monta_plano), então o catálogo mostra exatamente
as pastas que a cópia usaria. É derivado: pode ser refeito a qualquer hora a
partir de fotos.csv, classificacao.csv e sugestoes.csv.

Saída: <pasta>/organizar-fotos/catalogo.json
Uso:   python pipeline.py catalogo "CAMINHO/DA/PASTA"
"""
import json
from collections import Counter
from datetime import datetime
from pathlib import Path

from deterministico.aplicar import monta_plano
from deterministico.comum import le_classificacao, le_csv


def _base(origem, trabalho):
    """Pasta das fotos originais: o parâmetro, ou o origem.txt que a ingestão gravou."""
    if origem:
        return Path(origem).expanduser().resolve()
    txt = trabalho / "origem.txt"
    if txt.exists():
        return Path(txt.read_text(encoding="utf-8").strip()).resolve()
    return None


def exporta(trabalho, origem=None):
    trabalho = Path(trabalho)
    base = _base(origem, trabalho)
    plano = {}
    for p in monta_plano(trabalho, False, False, False):
        pid = str(p["id"] or "")
        plano[pid if pid else f"arq:{p['arq']}"] = p
    rotulos = le_classificacao(trabalho)
    miniaturas = trabalho / "miniaturas"

    itens = []
    for f in le_csv(trabalho / "fotos.csv"):
        fid = str(f.get("id") or "")
        chave = fid if fid else f"arq:{f.get('arquivo', '')}"
        p = plano.get(chave, {})
        r = rotulos.get(fid, {})
        sub = p.get("sub", "") or ""
        mini = miniaturas / f"{fid}.jpg"
        itens.append({
            "id": int(fid) if fid.isdigit() else fid,
            "arquivo": f.get("arquivo", ""),  # relativo à base
            "tipo": f.get("tipo", "foto"),
            "data": (f.get("data") or "")[:10],
            "pasta": sub.split("/")[0],
            "subpasta": sub,
            "origem_do_rotulo": p.get("origem", ""),
            "tags": p.get("tags", ""),
            "confianca": float(r["confianca"]) if r.get("confianca") else None,
            "camera": f.get("camera", ""),
            "largura": int(f["largura"]) if f.get("largura") else None,
            "altura": int(f["altura"]) if f.get("altura") else None,
            "lat": float(f["lat"]) if f.get("lat") else None,
            "lon": float(f["lon"]) if f.get("lon") else None,
            "cidade": f.get("cidade", ""),
            "pais": f.get("pais", ""),
            "grupo": f.get("grupo", ""),
            "duplicada_de": f.get("duplicada_de", ""),
            "miniatura": f"miniaturas/{fid}.jpg" if mini.exists() else None,
        })

    contagem = Counter(i["pasta"] for i in itens)
    dados = {
        "esquema": "brisar-catalogo/1",
        "gerado_em": datetime.now().isoformat(timespec="seconds"),
        "base": str(base) if base else None,
        "base_trabalho": str(trabalho.resolve()),
        "total": len(itens),
        "pastas": [{"nome": nome, "n": n} for nome, n in
                   sorted(contagem.items(), key=lambda kv: (kv[0].startswith("_"), -kv[1]))],
        "fotos": itens,
    }
    caminho = trabalho / "catalogo.json"
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")
    return caminho, dados

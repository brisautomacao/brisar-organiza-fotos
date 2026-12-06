"""
Camada determinística 2: monta as cartelas (16 miniaturas numeradas por imagem).

Quem olha as cartelas e escreve classificacao.csv é uma camada de decisão (humano, llm ou treino).
Esta camada só desenha. Sem LLM.

Entrada: fotos.csv, classificacao.csv, origem.txt
Saída:   cartelas/cartela-NNN.jpg e fotos.csv com a coluna cartela preenchida
Uso:     python pipeline.py cartelas "CAMINHO/DA/PASTA"
"""
import csv, sys
from pathlib import Path

from deterministico.comum import pasta_trabalho, le_csv, escreve_csv, le_classificacao, CAMPOS_FOTOS

try:
    from PIL import Image, ImageDraw, ImageFont, ImageOps
except ImportError:
    sys.exit("Falta a biblioteca Pillow. Rode:  python3 -m pip install pillow pillow-heif")
try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:
    pass

POR_CARTELA, COLUNAS, MINI = 16, 4, 300


def fonte(tam):
    for nome in ("arialbd.ttf", "Arial Bold.ttf", "DejaVuSans-Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf"):
        try:
            return ImageFont.truetype(nome, tam)
        except Exception:
            continue
    return ImageFont.load_default()


def miniatura(caminho):
    with Image.open(caminho) as img:
        img = ImageOps.exif_transpose(img).convert("RGB")
        img.thumbnail((MINI, MINI))
        return img.copy()


def monta_cartela(itens, destino):
    """itens = [(numero, miniatura)]; 4 colunas, número grande embaixo de cada foto"""
    pad, faixa = 14, 46
    larg = COLUNAS * MINI + (COLUNAS + 1) * pad
    linhas = (len(itens) + COLUNAS - 1) // COLUNAS
    alt = linhas * (MINI + faixa) + (linhas + 1) * pad
    folha = Image.new("RGB", (larg, alt), (245, 245, 243))
    d = ImageDraw.Draw(folha)
    f = fonte(32)
    for i, (num, mini) in enumerate(itens):
        x = pad + (i % COLUNAS) * (MINI + pad)
        y = pad + (i // COLUNAS) * (MINI + faixa + pad)
        quadro = Image.new("RGB", (MINI, MINI), (228, 228, 224))
        quadro.paste(mini, ((MINI - mini.width) // 2, (MINI - mini.height) // 2))
        folha.paste(quadro, (x, y))
        d.rectangle((x, y + MINI, x + MINI, y + MINI + faixa), fill=(20, 22, 27))
        txt = f"#{num}"
        w = d.textlength(txt, font=f)
        d.text((x + (MINI - w) / 2, y + MINI + 6), txt, font=f, fill=(255, 255, 255))
    folha.save(destino, quality=85)


def monta(origem):
    trabalho = pasta_trabalho(origem)
    origem = Path((trabalho / "origem.txt").read_text(encoding="utf-8").strip())
    fotos = le_csv(trabalho / "fotos.csv")
    feitas = le_classificacao(trabalho)

    # só fotos ainda sem rótulo entram nas cartelas (duplicadas e vídeos ficam de fora)
    faltam = [f for f in fotos if f["tipo"] == "foto" and str(f["id"]) not in feitas]
    faltam.sort(key=lambda f: int(f["id"]))

    for velha in (trabalho / "cartelas").glob("cartela-*.jpg"):
        velha.unlink()  # cartelas antigas saem; as já rotuladas não voltam

    for c in range(0, len(faltam), POR_CARTELA):
        grupo = faltam[c: c + POR_CARTELA]
        num = c // POR_CARTELA + 1
        nome = f"cartela-{num:03d}.jpg"
        monta_cartela([(f["id"], miniatura(origem / f["arquivo"])) for f in grupo], trabalho / "cartelas" / nome)
        for f in grupo:
            f["cartela"] = nome

    # o fotos.csv guarda em qual cartela cada foto caiu (vazio para as já rotuladas)
    marcadas = {f["arquivo"]: f.get("cartela", "") for f in faltam}
    for f in fotos:
        f["cartela"] = marcadas.get(f["arquivo"], "")
    escreve_csv(trabalho / "fotos.csv", CAMPOS_FOTOS, fotos)

    cartelas = (len(faltam) + POR_CARTELA - 1) // POR_CARTELA
    print(f"{len(faltam)} fotos sem rótulo em {cartelas} cartelas (16 por cartela)")
    print(f"Pasta: {trabalho / 'cartelas'}")
    return faltam

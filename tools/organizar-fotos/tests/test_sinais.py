"""
Testes da camada de sinais (scores/sinais.py), porta do classifica_midia.py e do detectar.py do drone.

As regras e a nitidez são testadas com imagens geradas. Os testes que precisam dos modelos ONNX
(rosto e placa) são pulados se os arquivos não estiverem em scores/modelos/ ou em BRISAR_MODELOS_DIR.
"""
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scores import sinais  # noqa: E402

TEM_MODELOS = (sinais.MODELOS / sinais.MODELO_ROSTO).exists() and (sinais.MODELOS / sinais.MODELO_PLACA).exists()
precisa_modelos = pytest.mark.skipif(not TEM_MODELOS, reason="modelos ONNX ausentes (ver scores/modelos/)")


@pytest.mark.parametrize("nit, orient, rosto, grande, esperado", [
    (500, "vertical", True, True, "retrato"),       # pessoa em close
    (500, "vertical", True, False, "cena_pessoa"),  # pessoa ao longe
    (10, "vertical", False, False, "descartar"),    # borrada
    (300, "vertical", False, False, "b-roll"),      # vertical e nítida
    (150, "horizontal", False, False, "cena"),      # paisagem
    (150, "vertical", False, False, "cena"),        # vertical mas não tão nítida
])
def test_situacao_segue_as_regras_do_drone(nit, orient, rosto, grande, esperado):
    assert sinais.situacao(nit, orient, rosto, grande) == esperado


def test_nitidez_de_foto_lisa_e_zero():
    assert sinais.nitidez(Image.new("RGB", (64, 64), (120, 120, 120))) == 0.0


def test_nitidez_sobe_com_detalhe():
    xadrez = Image.new("L", (64, 64), 0)
    for x in range(64):
        for y in range(64):
            if (x // 4 + y // 4) % 2:
                xadrez.putpixel((x, y), 255)
    assert sinais.nitidez(xadrez.convert("RGB")) > 1000


@pytest.mark.parametrize("w, h, esperado", [(800, 600, "horizontal"), (600, 800, "vertical"),
                                            (700, 700, "quadrado"), (0, 0, "")])
def test_orientacao(w, h, esperado):
    assert sinais._orientacao(w, h) == esperado


def test_nms_mantem_a_caixa_mais_confiante_entre_sobrepostas():
    caixas = [(0.10, 0.10, 0.30, 0.30, 0.9), (0.11, 0.11, 0.30, 0.30, 0.7), (0.70, 0.70, 0.10, 0.10, 0.8)]
    guardadas = sinais._nms(caixas, 0.3)
    assert [c[4] for c in guardadas] == [0.9, 0.8]


def test_modelo_ausente_avisa_como_copiar(tmp_path, monkeypatch):
    monkeypatch.setattr(sinais, "MODELOS", tmp_path)
    monkeypatch.setattr(sinais.Detector, "_cache", {})  # cache isolado, restaurado pelo pytest
    with pytest.raises(FileNotFoundError, match="scp otavio@drone"):
        sinais.Detector(rostos=True, placas=False)


@precisa_modelos
def test_imagem_lisa_nao_tem_rosto_nem_placa():
    det = sinais.Detector()
    lisa = Image.new("RGB", (640, 480), (90, 110, 130))
    sinal = sinais.analisa(lisa, det)
    assert sinal["n_rostos"] == 0
    assert sinal["n_placas"] == 0
    assert sinal["situacao"] == "descartar"  # lisa = sem detalhe = borrada pela regra
    assert sinal["riscos"] == "borrada"


@precisa_modelos
def test_pontuar_e_retomavel(tmp_path):
    from deterministico.comum import escreve_csv

    origem = tmp_path / "fotos"
    origem.mkdir()
    for n in range(3):
        Image.new("RGB", (200, 150), (40 * n, 90, 200)).save(origem / f"f{n}.jpg")
    trabalho = tmp_path / "organizar-fotos"
    trabalho.mkdir()
    (trabalho / "origem.txt").write_text(str(origem), encoding="utf-8")
    escreve_csv(trabalho / "fotos.csv", ["id", "arquivo", "tipo", "duplicada_de"],
                [{"id": str(n + 1), "arquivo": f"f{n}.jpg", "tipo": "foto", "duplicada_de": ""} for n in range(3)])

    sinais.pontuar(trabalho)
    primeira = (trabalho / "scores.csv").read_text(encoding="utf-8-sig")
    assert primeira.count("\n") == 4  # cabeçalho + 3 fotos

    sinais.pontuar(trabalho)  # rodar de novo não analisa nem duplica
    assert (trabalho / "scores.csv").read_text(encoding="utf-8-sig") == primeira

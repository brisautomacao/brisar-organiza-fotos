"""
Testes de regressão do catálogo (catalogo.json, o mapa da coleção que a IA da pessoa lê):
  1. o arquivo nasce com esquema, base e pastas com contagem
  2. cada item diz onde está, onde vai e quem decidiu
  3. vídeo sem rótulo cai em "Vídeos" e duplicada em "_Duplicadas"

Rodar a partir de tools/organizar-fotos:  python -m pytest tests -q
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deterministico.comum import CAMPOS_CLASSIFICACAO, CAMPOS_FOTOS, escreve_csv  # noqa: E402
from deterministico.catalogo import exporta  # noqa: E402


def _linha(**kwargs):
    base = {c: "" for c in CAMPOS_FOTOS}
    base.update(kwargs)
    return base


def _trabalho(tmp_path):
    origem = tmp_path / "fotos"
    origem.mkdir()
    trabalho = tmp_path / "organizar-fotos"
    trabalho.mkdir()
    (trabalho / "origem.txt").write_text(str(origem), encoding="utf-8")
    escreve_csv(trabalho / "fotos.csv", CAMPOS_FOTOS, [
        _linha(id="1", arquivo="praia.jpg", tipo="foto", data="2026-04-24 10:00",
               camera="iPhone", largura="4032", altura="3024", cidade="Floripa", pais="Brasil"),
        _linha(id="2", arquivo="rua.jpg", tipo="foto"),
        _linha(id="3", arquivo="clip.mp4", tipo="video"),
        _linha(id="4", arquivo="copia.jpg", tipo="duplicada", duplicada_de="1"),
        _linha(arquivo="sem-id.mp4", tipo="video"),
        _linha(arquivo="outro.mp4", tipo="video"),
    ])
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO, [
        {"id": "1", "pasta": "Praia", "tags": "", "origem": "humano", "confianca": "1.0"},
    ])
    return trabalho


def test_catalogo_tem_esquema_base_e_pastas(tmp_path):
    trabalho = _trabalho(tmp_path)
    caminho, dados = exporta(trabalho)

    assert caminho == trabalho / "catalogo.json"
    assert dados["esquema"] == "brisar-catalogo/1"
    assert dados["base"] == str(tmp_path / "fotos")
    assert dados["total"] == 6
    nomes = {p["nome"]: p["n"] for p in dados["pastas"]}
    assert nomes == {"Praia": 1, "Vídeos": 3, "_Sem pasta": 1, "_Duplicadas": 1}


def test_item_diz_onde_esta_onde_vai_e_quem_decidiu(tmp_path):
    trabalho = _trabalho(tmp_path)
    _, dados = exporta(trabalho)
    por_id = {i["id"]: i for i in dados["fotos"]}

    praia = por_id[1]
    assert praia["arquivo"] == "praia.jpg"
    assert praia["pasta"] == "Praia" and praia["subpasta"] == "Praia"
    assert praia["origem_do_rotulo"] == "humano" and praia["confianca"] == 1.0
    assert praia["data"] == "2026-04-24"
    assert praia["largura"] == 4032 and praia["cidade"] == "Floripa"
    assert praia["miniatura"] is None  # fixture não gera miniaturas

    assert por_id[2]["pasta"] == "_Sem pasta" and por_id[2]["origem_do_rotulo"] == ""
    assert por_id[3]["pasta"] == "Vídeos"
    assert por_id[4]["pasta"] == "_Duplicadas" and por_id[4]["duplicada_de"] == "1"


def test_videos_sem_id_nao_colidem(tmp_path):
    trabalho = _trabalho(tmp_path)
    _, dados = exporta(trabalho)
    videos = [i["arquivo"] for i in dados["fotos"] if i["tipo"] == "video" and not i["id"]]
    assert sorted(videos) == ["outro.mp4", "sem-id.mp4"]  # um item por vídeo, mesmo sem id

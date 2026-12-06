"""
Testes de regressão para três correções:
  1. zip com caminho que escapa da pasta não deixa pasta extraída para trás
  2. resposta humana de uma foto já sorteada antes conta e vira semente
  3. a liberação das sugestões exige 30+ amostras e 95%+ de acerto

Rodar a partir de tools/organizar-fotos:  python -m pytest tests -q
"""
import csv
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from deterministico.comum import CAMPOS_CLASSIFICACAO, escreve_csv, le_csv  # noqa: E402
from deterministico.ingestao import prepara_origem  # noqa: E402
from treino.avalia import avalia  # noqa: E402


def test_zip_com_caminho_que_escapa_nao_deixa_pasta(tmp_path):
    zip_path = tmp_path / "malicioso.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("ok.jpg", b"x")
        z.writestr("../fuga.jpg", b"y")

    with pytest.raises(SystemExit):
        prepara_origem(str(zip_path))

    assert not (tmp_path / "malicioso-extraido").exists()
    assert not (tmp_path / "fuga.jpg").exists()


def test_zip_valido_extrai_so_midia(tmp_path):
    zip_path = tmp_path / "ok.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("fotos/a.jpg", b"x")
        z.writestr("leia-me.txt", b"nao e midia")

    destino = prepara_origem(str(zip_path))

    assert destino == tmp_path / "ok-extraido"
    assert (destino / "fotos" / "a.jpg").read_bytes() == b"x"
    assert not (destino / "leia-me.txt").exists()


def _trabalho(tmp_path):
    trabalho = tmp_path / "organizar-fotos"
    trabalho.mkdir()
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO, [])
    return trabalho


def _amostra(trabalho, linhas):
    escreve_csv(trabalho / "validacao.csv", ["id", "pasta_sugerida", "confianca", "pasta_correta"], linhas)


def test_correcao_de_foto_ja_sorteada_antes_conta_e_vira_semente(tmp_path):
    trabalho = _trabalho(tmp_path)
    # rodada anterior: foto 6 foi sorteada e confirmada como Grupo A
    escreve_csv(trabalho / "validacao_feitas.csv", ["id", "pasta_sugerida", "confianca", "pasta_correta"],
                [{"id": "6", "pasta_sugerida": "Grupo A", "confianca": "1.0", "pasta_correta": "Grupo A"}])
    # rodada atual: a mesma foto 6 é sorteada de novo, e agora o humano corrige para Grupo B
    _amostra(trabalho, [{"id": "6", "pasta_sugerida": "Grupo A", "confianca": "1.0", "pasta_correta": "Grupo B"}])

    avalia(trabalho)

    semente = {r["id"]: r["pasta"] for r in le_csv(trabalho / "classificacao.csv")}
    assert semente.get("6") == "Grupo B", "a correção nova precisa virar rótulo humano"
    historico = le_csv(trabalho / "validacao_feitas.csv")
    assert len(historico) == 2, "cada resposta da rodada vai para o histórico"
    metricas = le_csv(trabalho / "metricas.csv")
    assert metricas[-1]["acertos"] == "1" and metricas[-1]["amostras"] == "2"


def test_liberacao_exige_30_amostras_e_95_por_cento(tmp_path):
    trabalho = _trabalho(tmp_path)
    linhas = [{"id": str(i), "pasta_sugerida": "Grupo A", "confianca": "1.0", "pasta_correta": "Grupo A"}
              for i in range(8)]
    _amostra(trabalho, linhas)
    assert avalia(trabalho) is False, "8 amostras, mesmo com 100%, não liberam"
    assert le_csv(trabalho / "metricas.csv")[-1]["liberado"] == "nao"

    linhas = [{"id": str(i), "pasta_sugerida": "Grupo A", "confianca": "1.0", "pasta_correta": "Grupo A"}
              for i in range(100, 130)]
    _amostra(trabalho, linhas)
    assert avalia(trabalho) is True, "30 amostras com 100% (acumulado 38/38) liberam"
    assert le_csv(trabalho / "metricas.csv")[-1]["liberado"] == "sim"


def test_liberacao_bloqueada_com_acuracia_abaixo_de_95(tmp_path):
    trabalho = _trabalho(tmp_path)
    # 30 acertos
    _amostra(trabalho, [{"id": str(i), "pasta_sugerida": "Grupo A", "confianca": "1.0",
                         "pasta_correta": "Grupo A"} for i in range(30)])
    assert avalia(trabalho) is True
    # 10 erros em 30: acumulado 50/60 = 83%, abaixo de 95%
    _amostra(trabalho, [{"id": str(100 + k), "pasta_sugerida": "Grupo A", "confianca": "1.0",
                         "pasta_correta": "Grupo B" if k < 10 else "Grupo A"} for k in range(30)])
    assert avalia(trabalho) is False
    assert le_csv(trabalho / "metricas.csv")[-1]["liberado"] == "nao"


def test_visao_exporta_so_o_que_o_aplicar_copiaria(tmp_path):
    from deterministico.visao import exporta

    trabalho = _trabalho(tmp_path)
    escreve_csv(trabalho / "fotos.csv",
                ["id", "arquivo", "data", "tipo", "duplicada_de", "parecida_com", "grupo", "cidade", "pais"],
                [{"id": "1", "arquivo": "a.jpg", "data": "2026-04-28 10:00:00", "tipo": "foto", "grupo": "2026-04-28 lugar 1", "cidade": "Tóquio", "pais": "Japão"},
                 {"id": "2", "arquivo": "b.jpg", "data": "2026-04-28 11:00:00", "tipo": "foto", "grupo": "2026-04-28 lugar 1", "cidade": "Tóquio", "pais": "Japão"},
                 {"id": "3", "arquivo": "c.jpg", "data": "2026-05-01 09:00:00", "tipo": "foto", "grupo": "", "cidade": "", "pais": ""}])
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO,
                [{"id": "1", "pasta": "Viagens", "tags": "", "origem": "humano", "confianca": "1"},
                 {"id": "2", "pasta": "Viagens", "tags": "", "origem": "llm", "confianca": "0.8"}])

    caminho, dados = exporta(trabalho)

    assert caminho == trabalho / "visao.json"
    por_nome = {p["nome"]: p for p in dados["pastas"]}
    assert por_nome["Viagens"]["n"] == 2 and por_nome["Viagens"]["rotulos"] == 2
    assert por_nome["Viagens"]["locais"] == [["Japão", "Tóquio", 2]]
    assert por_nome["_Sem pasta"]["n"] == 1
    assert dados["total"] == 3
    assert dados["sugestoes_liberadas"] is False
    assert caminho.exists()


def test_atualiza_visao_regenera_o_json_para_o_painel(tmp_path, capsys):
    import pipeline

    trabalho = _trabalho(tmp_path)
    escreve_csv(trabalho / "fotos.csv",
                ["id", "arquivo", "data", "tipo", "duplicada_de", "parecida_com", "grupo", "cidade", "pais"],
                [{"id": "1", "arquivo": "a.jpg", "data": "2026-04-28 10:00:00", "tipo": "foto", "grupo": "", "cidade": "", "pais": ""}])
    assert not (trabalho / "visao.json").exists()

    pipeline.atualiza_visao(trabalho)

    assert (trabalho / "visao.json").exists()
    assert "Visão atualizada: 1 fotos" in capsys.readouterr().out


def test_rotulo_humano_da_pagina_troca_o_anterior_e_nao_some(tmp_path):
    import pipeline

    trabalho = _trabalho(tmp_path)
    escreve_csv(trabalho / "fotos.csv",
                ["id", "arquivo", "data", "tipo", "duplicada_de", "parecida_com", "grupo", "cidade", "pais"],
                [{"id": "1", "arquivo": "a.jpg", "data": "2026-04-28 10:00:00", "tipo": "foto", "grupo": "", "cidade": "", "pais": ""},
                 {"id": "2", "arquivo": "b.jpg", "data": "2026-04-28 11:00:00", "tipo": "foto", "grupo": "", "cidade": "", "pais": ""}])
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO,
                [{"id": "1", "pasta": "Errada", "tags": "", "origem": "llm", "confianca": "1"}])

    pipeline.salva_rotulos(trabalho, [{"id": 1, "pasta": "Praia"}, {"id": 2, "pasta": "Comida"}])

    por_id = {str(l["id"]): l for l in le_csv(trabalho / "classificacao.csv")}
    assert por_id["1"]["pasta"] == "Praia" and por_id["1"]["origem"] == "humano"
    assert por_id["2"]["pasta"] == "Comida" and por_id["2"]["origem"] == "humano"

    lista = pipeline.fotos_json(trabalho)
    assert {f["id"]: f["pasta"] for f in lista["fotos"]} == {1: "Praia", 2: "Comida"}
    assert lista["pastas"] == ["Comida", "Praia"]


def test_llm_nao_troca_rotulo_humano(tmp_path):
    import pipeline

    trabalho = _trabalho(tmp_path)
    escreve_csv(trabalho / "fotos.csv",
                ["id", "arquivo", "data", "tipo", "duplicada_de", "parecida_com", "grupo", "cidade", "pais"],
                [{"id": "1", "arquivo": "a.jpg", "data": "2026-04-28 10:00:00", "tipo": "foto", "grupo": "", "cidade": "", "pais": ""}])
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO,
                [{"id": "1", "pasta": "Minha", "tags": "", "origem": "humano", "confianca": "1"}])

    gravados, puladas = pipeline.rotula(trabalho, [{"id": 1, "pasta": "Outra"}])

    assert gravados == 0 and puladas == ["1"]
    assert le_csv(trabalho / "classificacao.csv")[0]["pasta"] == "Minha"

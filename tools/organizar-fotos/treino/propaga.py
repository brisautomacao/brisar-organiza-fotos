"""
Camada de treino: propaga rótulos por vizinhança visual e pede validação humana por amostra.

Camadas de aprendizado (cada uma depende da anterior):
  0. semente   humano (e llm) rotulam fotos em classificacao.csv. É a verdade de partida.
  1. propaga   uma foto sem rótulo recebe a pasta dos vizinhos visuais rotulados, se houver
               consenso. Gera sugestoes.csv. Sugestões nunca viram semente (evita deriva).
  2. valida    uma amostra das sugestões vai pra validacao.csv. O humano preenche pasta_correta.
  3. libera    avaliar.py calcula a acurácia acumulada. Só com acurácia >= 0.95 em >= 30 amostras
               o aplicar.py passa a usar as sugestões. Correções humanas viram semente.

Sem LLM e sem rede. Vizinhança é força bruta: adequada para dezenas de milhares de fotos.
"""
import random
from pathlib import Path

from deterministico.comum import le_csv, le_classificacao, escreve_csv, CAMPOS_SUGESTOES

# Calibrados em 712 rótulos da Ásia (treino/calibra.py, leave-one-out, 2026-12-06):
# dist 13, k 3, consenso 0.8 -> acurácia 95.6% com cobertura 19.1%. Dist 14 chega a 95.2%
# com cobertura 20.4%; escolhi 13 pela folga sobre a meta de 95%.
DIST_MAX = 13         # bits de diferença (de 64) para considerar uma foto vizinha
K_VIZINHOS = 3        # quantos vizinhos rotulados olhar
MIN_VIZINHOS = 2      # abaixo disso não sugere
CONSENSO = 0.8        # fração dos vizinhos que precisa concordar
TAMANHO_AMOSTRA = 30  # sugestões por rodada de validação


def _bits(hexa):
    return int(hexa, 16)


def vizinhos_de(v, sementes_bits, dist_max=DIST_MAX):
    """[(distancia, pasta)] das sementes a até dist_max bits de v, da mais próxima para a mais longe"""
    return sorted((d, pasta) for d, pasta in ((bin(v ^ s).count("1"), p) for s, p in sementes_bits) if d <= dist_max)


def decide(vizinhos, k=K_VIZINHOS, min_viz=MIN_VIZINHOS, consenso_min=CONSENSO):
    """
    Regra pura. Recebe os vizinhos já ordenados e devolve (pasta, consenso) ou None.
    None = não sugere (poucos vizinhos ou consenso insuficiente).
    """
    perto = vizinhos[:k]
    if len(perto) < min_viz:
        return None
    contagem = {}
    for _, pasta in perto:
        contagem[pasta] = contagem.get(pasta, 0) + 1
    pasta, n = max(contagem.items(), key=lambda x: x[1])
    consenso = n / len(perto)
    return (pasta, consenso) if consenso >= consenso_min else None


def propaga(trabalho):
    fotos = [f for f in le_csv(Path(trabalho) / "fotos.csv") if f["tipo"] == "foto" and f.get("visual")]
    rotulos = le_classificacao(Path(trabalho))
    sementes_bits = [(_bits(f["visual"]), rotulos[str(f["id"])]["pasta"])
                     for f in fotos if str(f["id"]) in rotulos]

    sugestoes, pendentes = [], []
    for f in fotos:
        if str(f["id"]) in rotulos:
            continue
        vizinhos = vizinhos_de(_bits(f["visual"]), sementes_bits)
        if len(vizinhos) < MIN_VIZINHOS:
            pendentes.append({"id": f["id"], "arquivo": f["arquivo"], "motivo": "sem vizinho rotulado"})
            continue
        decisao = decide(vizinhos)
        if decisao:
            pasta, consenso = decisao
            sugestoes.append({"id": f["id"], "pasta": pasta, "origem": "auto",
                              "confianca": round(consenso, 2), "vizinhos": min(len(vizinhos), K_VIZINHOS)})
        else:
            pendentes.append({"id": f["id"], "arquivo": f["arquivo"], "motivo": "vizinhos discordam"})

    escreve_csv(Path(trabalho) / "sugestoes.csv", CAMPOS_SUGESTOES, sugestoes)
    escreve_csv(Path(trabalho) / "fila_humana.csv", ["id", "arquivo", "motivo"], pendentes)
    _amostra(Path(trabalho), sugestoes)
    print(f"Sementes (humano/llm): {len(sementes_bits)}")
    print(f"Sugestões automáticas: {len(sugestoes)}")
    print(f"Fila pra humano: {len(pendentes)} (fila_humana.csv)")
    return sugestoes, pendentes


def _amostra(trabalho, sugestoes):
    """monta a amostra de validação, só se a anterior já foi avaliada"""
    caminho = trabalho / "validacao.csv"
    if any(l.get("pasta_correta", "").strip() == "" for l in le_csv(caminho)):
        return  # ainda tem amostra pendente de preencher
    if not sugestoes:
        return
    rng = random.Random(len(le_csv(trabalho / "validacao_feitas.csv")))
    amostra = rng.sample(sugestoes, min(TAMANHO_AMOSTRA, len(sugestoes)))
    escreve_csv(caminho, ["id", "pasta_sugerida", "confianca", "pasta_correta"],
                [{"id": s["id"], "pasta_sugerida": s["pasta"], "confianca": s["confianca"],
                  "pasta_correta": ""} for s in amostra])

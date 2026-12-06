"""
Camada de treino: confere a amostra preenchida pelo humano e decide se as sugestões são liberadas.

Lê validacao.csv (com pasta_correta preenchida), arquiva em validacao_feitas.csv, grava
correções como rótulos humanos em classificacao.csv (viram sementes) e acrescenta uma linha em
metricas.csv com a acurácia acumulada.

Uso: python pipeline.py avaliar "CAMINHO/DA/PASTA"
"""
from datetime import datetime
from pathlib import Path

from deterministico.comum import le_csv, escreve_csv, CAMPOS_CLASSIFICACAO
from treino.estado import LIMIAR_ACURACIA, MIN_AMOSTRAS

CAMPOS_METRICAS = ["data", "amostras", "acertos", "acuracia_acumulada", "liberado"]


def _norm(p):
    return (p or "").strip().lower()


def avalia(trabalho):
    trabalho = Path(trabalho)
    validacao = le_csv(trabalho / "validacao.csv")
    feitas = [l for l in validacao if (l.get("pasta_correta") or "").strip()]
    if not feitas:
        print("Nada para avaliar: preencha pasta_correta em validacao.csv.")
        return None

    # Cada linha preenchida é uma resposta desta rodada, mesmo que a foto já tenha aparecido numa
    # rodada anterior (a amostra sorteia de todas as sugestões). Não deduplicar: senão a correção
    # nova é descartada em silêncio. validacao.csv é zerado no fim, então não há reprocessamento.
    arquivo = trabalho / "validacao_feitas.csv"
    historico = le_csv(arquivo)
    novos = feitas
    escreve_csv(arquivo, ["id", "pasta_sugerida", "confianca", "pasta_correta"], historico + [
        {"id": l["id"], "pasta_sugerida": l["pasta_sugerida"], "confianca": l["confianca"],
         "pasta_correta": l["pasta_correta"]} for l in novos])

    # correções humanas viram semente em classificacao.csv
    corrigidas = [l for l in novos if _norm(l["pasta_correta"]) != _norm(l["pasta_sugerida"])]
    classif = le_csv(trabalho / "classificacao.csv")
    classif += [{"id": l["id"], "pasta": l["pasta_correta"].strip(), "tags": "", "origem": "humano",
                 "confianca": "1"} for l in corrigidas]
    escreve_csv(trabalho / "classificacao.csv", CAMPOS_CLASSIFICACAO, classif)

    todas = historico + novos
    acertos = sum(1 for l in todas if _norm(l["pasta_correta"]) == _norm(l["pasta_sugerida"]))
    acuracia = acertos / len(todas)
    liberado = len(todas) >= MIN_AMOSTRAS and acuracia >= LIMIAR_ACURACIA

    metricas = trabalho / "metricas.csv"
    linhas = le_csv(metricas)
    linhas.append({"data": datetime.now().strftime("%Y-%m-%d %H:%M"), "amostras": len(todas),
                   "acertos": acertos, "acuracia_acumulada": f"{acuracia:.3f}",
                   "liberado": "sim" if liberado else "nao"})
    escreve_csv(metricas, CAMPOS_METRICAS, linhas)

    print(f"Amostras acumuladas: {len(todas)}, acertos: {acertos}, acurácia: {acuracia:.1%}")
    print(f"Correções humanas (viraram sementes): {len(corrigidas)}")
    print(f"Sugestões liberadas pro aplicar: {'SIM' if liberado else 'NÃO'} "
          f"(precisa de {MIN_AMOSTRAS}+ amostras e {LIMIAR_ACURACIA:.0%}+)")
    # a amostra atual foi consumida: zera para a próxima rodada ser gerada pelo treinar
    escreve_csv(trabalho / "validacao.csv", ["id", "pasta_sugerida", "confianca", "pasta_correta"], [])
    return liberado

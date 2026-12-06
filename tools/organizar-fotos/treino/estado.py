"""
Estado da camada de treino: quando as sugestões automáticas podem ser usadas.

Fonte única: a última linha de metricas.csv. Não há outro interruptor.
"""
from pathlib import Path

from deterministico.comum import le_csv

LIMIAR_ACURACIA = 0.95  # acurácia acumulada mínima para liberar
MIN_AMOSTRAS = 30       # e número mínimo de amostras validadas
CONFIANCA_MIN = 0.9     # sugestão só é usada acima disso


def liberado(trabalho):
    linhas = le_csv(Path(trabalho) / "metricas.csv")
    return bool(linhas) and linhas[-1].get("liberado") == "sim"


def sugestoes_liberadas(trabalho):
    """id -> linha de sugestoes.csv, só se a validação liberou. Caso contrário, vazio."""
    trabalho = Path(trabalho)
    if not liberado(trabalho):
        return {}
    saida = {}
    for s in le_csv(trabalho / "sugestoes.csv"):
        if float(s.get("confianca") or 0) >= CONFIANCA_MIN:
            saida[str(s["id"])] = {"pasta": s["pasta"], "tags": "", "origem": "auto"}
    return saida

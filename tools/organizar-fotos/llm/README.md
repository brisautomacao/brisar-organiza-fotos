# Camada LLM (opcional)

Única camada que pode chamar um modelo de linguagem. Nenhum código fora daqui importa SDK de LLM.

Entrada: `cartelas/cartela-NNN.jpg` (gerada por `deterministico/cartelas.py`).
Saída: linhas em `classificacao.csv` com `origem = llm` e `confianca` preenchida.

Se você não usa LLM, esta pasta fica vazia e as cartelas são preenchidas por humano.
Os prompts de hoje estão em `PROMPTS.txt` da pasta de origem e migram para cá quando forem
versionados.

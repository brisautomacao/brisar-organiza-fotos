#!/usr/bin/env bash
# Instala a skill brisar-organiza-fotos e a pipeline no seu computador.
# Uso: ./install.sh   (rode uma vez; depois é só git pull para atualizar)
set -euo pipefail

RAIZ="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-python3}"

if ! command -v "$PY" >/dev/null 2>&1; then
  echo "Erro: não encontrei o Python 3. Instale o Python 3.10 ou mais novo e rode de novo." >&2
  exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "Erro: a versão do Python é antiga. Precisa ser 3.10 ou mais novo." >&2
  exit 1
fi

echo "1/3 Preparando o ambiente da pipeline (tools/organizar-fotos/.venv)..."
cd "$RAIZ/tools/organizar-fotos"
"$PY" -m venv .venv
.venv/bin/python -m pip install --quiet --upgrade pip
.venv/bin/python -m pip install --quiet -r requirements.txt

echo "2/3 Instruções da skill: $RAIZ/SKILL.md (qualquer agente pode seguir este arquivo)"

echo "3/3 Conferindo opcionais..."
if ! command -v ffprobe >/dev/null 2>&1; then
  echo "  Aviso: ffprobe não encontrado. Vídeos entram sem GPS e sem local. Para ter, instale o ffmpeg."
fi

cat <<MSG

Pronto. Para organizar, siga SKILL.md na raiz do repositório.
Para testar a pipeline sem fotos reais: cd tools/organizar-fotos && .venv/bin/python -m pytest tests -q
MSG

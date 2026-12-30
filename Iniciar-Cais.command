#!/bin/sh
# Duplo clique no Finder: abre o Cais a partir do código-fonte (macOS). Tudo acontece em cais.py; opções: ./Iniciar-Cais.command --help
RAIZ="$(cd "$(dirname "$0")" && pwd)" || exit 1
# Sem a marca, a instalação não terminou: quem refaz o ambiente é o Python do sistema, de fora dele.
if [ -x "$RAIZ/.venv/bin/python" ] && [ -f "$RAIZ/.venv/.requirements.sha256" ]; then
  exec "$RAIZ/.venv/bin/python" "$RAIZ/cais.py" "$@"
fi
# O /usr/bin/python3 fica de fora: é antigo e, sem as ferramentas da Apple, só abre um pedido de instalação.
PATH="/opt/homebrew/bin:/usr/local/bin:$PATH:$HOME/.local/bin"
for v in 3.14 3.13 3.12 3.15; do
  # do PATH ou do Homebrew, do instalador do python.org ou do uv; o "import" descarta o atalho que existe e não funciona
  for p in "$(command -v "python$v")" "/Library/Frameworks/Python.framework/Versions/$v/bin/python3" "$HOME/.local/share/uv/python/cpython-$v"*"/bin/python$v"; do
    if [ -n "$p" ] && [ -x "$p" ] && "$p" -c "import ensurepip, venv" >/dev/null 2>&1; then
      exec "$p" "$RAIZ/cais.py" "$@"
    fi
  done
done
echo "Python 3.12, 3.13, 3.14 ou 3.15 não encontrado. Instale em https://www.python.org/downloads/ (ou: brew install python@3.14) e rode de novo."
echo "(Python 3.12 to 3.15 not found. Install it and run this again. Nothing was changed.)"
exit 1

"""Ponto de entrada do hook (chamado pelo CLI como script solto).

    <python> hook_entry.py [--data-dir <pasta>] [--cli <perfil>]   (JSON do evento no stdin)

Roda também com o Python base (sys._base_executable, sem o venv): só usa a
biblioteca padrão e acha o pacote `co` pela pasta deste arquivo. `--cli`
normaliza eventos de outros CLIs e silencia o stdout deles (co/hook.py).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from co.hook import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())

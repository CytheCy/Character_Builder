#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"
if ! python3 -c 'import PySide6' >/dev/null 2>&1; then
    python3 -m venv .venv
    .venv/bin/python -m pip install .
fi
chmod +x run.sh
python3 - "$APP_DIR" <<'PY'
from pathlib import Path
import os
import sys
root = Path(sys.argv[1])
data = Path(os.environ.get('XDG_DATA_HOME', str(Path.home() / '.local/share')))
apps = data / 'applications'
icons = data / 'icons/hicolor/scalable/apps'
apps.mkdir(parents=True, exist_ok=True)
icons.mkdir(parents=True, exist_ok=True)
(icons / 'io.github.characterbuilder.CharacterBuilder.svg').write_bytes((root / 'assets/character-builder.svg').read_bytes())
# Desktop Exec quoting is distinct from shell quoting.
quoted = str(root / 'run.sh').replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$').replace('%', '%%')
(apps / 'io.github.characterbuilder.CharacterBuilder.desktop').write_text(
    '[Desktop Entry]\nVersion=1.0\nType=Application\nName=Character Builder\n'
    'Comment=Character portraits and Markdown notes\n'
    f'Exec="{quoted}"\n'
    'Icon=io.github.characterbuilder.CharacterBuilder\nTerminal=false\n'
    'Categories=Office;Qt;\nKeywords=characters;writing;notes;portraits;\n', encoding='utf-8')
print('Installed Character Builder in your application menu.')
PY
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${XDG_DATA_HOME:-$HOME/.local/share}/applications"
fi

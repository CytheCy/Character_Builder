"""Project discovery and loss-resistant UTF-8 note storage."""
from dataclasses import dataclass
import json
from pathlib import Path
import re

from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtGui import QImageReader


class ProjectError(Exception):
    pass


@dataclass(frozen=True)
class Character:
    image: Path
    note: Path

    @property
    def name(self) -> str:
        return self.image.stem


def discover_groups(folder: Path) -> list[Path]:
    """Each immediate subfolder is a group; ignore hidden and legacy Notes folders."""
    if not folder.is_dir():
        raise ProjectError(f"The project folder does not exist:\n{folder}")
    return sorted((p for p in folder.iterdir()
                   if p.is_dir() and not p.name.startswith('.') and p.name.casefold() != 'notes'),
                  key=lambda p: (p.name.casefold(), p.name))


def discover(folder: Path) -> list[Character]:
    """Scan direct children only. Never traverse Notes or modify existing notes."""
    if not folder.is_dir():
        raise ProjectError(f"The project folder does not exist:\n{folder}")
    formats = {'.' + bytes(f).decode().lower() for f in QImageReader.supportedImageFormats()}
    # PDF/SVG are documents rather than character portraits.
    formats -= {'.pdf', '.svg', '.svgz'}
    images = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in formats),
                    key=lambda p: (p.stem.casefold(), p.name))
    stems: set[str] = set()
    for image in images:
        if image.stem in stems:
            raise ProjectError(f'Two images are named "{image.stem}". Rename one so each portrait has its own Markdown file.')
        stems.add(image.stem)
    notes = folder / 'Notes'
    notes.mkdir(exist_ok=True)
    characters = [Character(image, notes / f'{image.stem}.md') for image in images]
    for character in characters:
        try:
            with character.note.open('x', encoding='utf-8'):
                pass
        except FileExistsError:
            if not character.note.is_file():
                raise ProjectError(f'The note path is not a file:\n{character.note}')
    return characters


def read_note(path: Path) -> tuple[str, bytes]:
    data = path.read_bytes()
    return data.decode('utf-8'), data


def split_note_metadata(text: str) -> tuple[str, str]:
    """Keep YAML front matter separate from the editable Markdown body."""
    lines = text.splitlines(keepends=True)
    if lines and lines[0].strip() == '---':
        for index, line in enumerate(lines[1:], 1):
            if line.strip() in ('---', '...'):
                return ''.join(lines[:index + 1]), ''.join(lines[index + 1:])
    return '', text


def read_birth_year(metadata: str) -> str:
    """Read the single-line string scalar used for birth_year."""
    match = re.search(r'^birth_year:[ \t]*(.*)$', metadata, re.MULTILINE)
    if not match:
        return ''
    value = match[1].strip()
    if value.startswith('"'):
        try:
            decoded, _ = json.JSONDecoder().raw_decode(value)
            return decoded if isinstance(decoded, str) else ''
        except ValueError:
            return ''
    if value.startswith("'"):
        match = re.match(r"'((?:[^']|'')*)'", value)
        return match[1].replace("''", "'") if match else ''
    value = re.split(r'\s+#', value, maxsplit=1)[0].rstrip()
    return '' if value in ('null', 'Null', 'NULL', '~') or value.startswith('#') else value


def write_birth_year(metadata: str, year: str) -> str:
    """Update only our field, preserving other front matter verbatim."""
    if year == read_birth_year(metadata):
        return metadata
    newline = '\r\n' if '\r\n' in metadata else '\n'
    entry = f'birth_year: {json.dumps(year, ensure_ascii=False)}{newline}' if year else ''
    if not metadata:
        return f'---{newline}{entry}---{newline}' if entry else ''
    lines = metadata.splitlines(keepends=True)
    result = [lines[0]]
    found = False
    for line in lines[1:-1]:
        if line.startswith('birth_year:'):
            if not found:
                result.append(entry)
                found = True
        else:
            result.append(line)
    if not found:
        result.append(entry)
    result.append(lines[-1])
    return ''.join(result)


def save_note(path: Path, text: str, expected: bytes) -> bytes:
    """Refuse to overwrite external edits; replace atomically after a full write."""
    try:
        current = path.read_bytes()
    except FileNotFoundError:
        current = None
    if current != expected:
        raise ProjectError('This note changed outside the app. Your draft is still in the editor. '
                           'Copy your draft to a separate file before reopening the app to read the external version.')
    data = text.encode('utf-8')
    file = QSaveFile(str(path))
    if not file.open(QIODevice.OpenModeFlag.WriteOnly):
        raise ProjectError(file.errorString())
    if file.write(data) != len(data):
        file.cancelWriting()
        raise ProjectError(file.errorString())
    if not file.commit():
        raise ProjectError(file.errorString())
    return data

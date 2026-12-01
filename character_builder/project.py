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
    return read_metadata_text(metadata, 'birth_year')


def read_metadata_text(metadata: str, field: str) -> str:
    """Read a text scalar, including escaped newlines in quoted strings."""
    match = re.search(rf'^{re.escape(field)}:[ \t]*(.*)$', metadata, re.MULTILINE)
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
    return write_metadata_text(metadata, 'birth_year', year)


def write_metadata_text(metadata: str, field: str, value: str) -> str:
    """Update only our field, preserving other front matter verbatim."""
    if value == read_metadata_text(metadata, field):
        return metadata
    newline = '\r\n' if '\r\n' in metadata else '\n'
    entry = f'{field}: {json.dumps(value, ensure_ascii=False)}{newline}' if value else ''
    if not metadata:
        return f'---{newline}{entry}---{newline}' if entry else ''
    lines = metadata.splitlines(keepends=True)
    result = [lines[0]]
    found = False
    for line in lines[1:-1]:
        if line.startswith(f'{field}:'):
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


def read_linked(metadata: str) -> list[str]:
    """Read the JSON flow sequence (valid YAML) written for character links."""
    return read_relationship(metadata, 'linked')


def read_relationship(metadata: str, field: str) -> list[str]:
    """Read a named character list from front matter."""
    match = re.search(rf'^{re.escape(field)}:[ \t]*(.*)$', metadata, re.MULTILINE)
    if not match:
        return []
    try:
        names = json.loads(match[1])
    except ValueError as error:
        raise ProjectError(f'The {field} metadata must be a JSON array of character names.') from error
    if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
        raise ProjectError(f'The {field} metadata must be a JSON array of character names.')
    return list(dict.fromkeys(names))


def write_linked(metadata: str, names: list[str]) -> str:
    """Change only the linked field, keeping unrelated metadata intact."""
    return write_relationship(metadata, 'linked', names)


def write_relationship(metadata: str, field: str, names: list[str]) -> str:
    """Change one character list while preserving unrelated metadata."""
    names = sorted(set(names), key=lambda name: (name.casefold(), name))
    if names == read_relationship(metadata, field):
        return metadata
    newline = '\r\n' if '\r\n' in metadata else '\n'
    entry = f'{field}: {json.dumps(names, ensure_ascii=False)}{newline}' if names else ''
    if not metadata:
        return f'---{newline}{entry}---{newline}' if entry else ''
    lines = metadata.splitlines(keepends=True)
    body = [line for line in lines[1:-1] if not line.startswith(f'{field}:')]
    return ''.join([lines[0], *body, entry, lines[-1]])


def set_character_link(character: Character, other: Character, linked: bool,
                       expected: bytes) -> tuple[str, bytes]:
    """Save both ends of a link."""
    return set_character_relationship(character, other, linked, expected, 'linked')


def set_character_relationship(character: Character, other: Character, added: bool,
                               expected: bytes, field: str) -> tuple[str, bytes]:
    """Save both ends, reversing parent/child direction; roll back partial writes."""
    inverse = {'linked': 'linked', 'children': 'parents', 'parents': 'children'}[field]
    if character == other:
        raise ProjectError('A character cannot link to itself.')
    original_text, original = read_note(character.note)
    if original != expected:
        raise ProjectError('This note changed outside the app. Refresh before changing links.')
    other_text, other_original = read_note(other.note)
    updates = []
    for person, target, text, before, key in (
        (character, other, original_text, original, field),
        (other, character, other_text, other_original, inverse),
    ):
        metadata, body = split_note_metadata(text)
        names = read_relationship(metadata, key)
        names = [name for name in names if name != target.name]
        if added:
            names.append(target.name)
        metadata = write_relationship(metadata, key, names)
        if metadata and not metadata.endswith('\n'):
            metadata += '\n'
        updates.append((person.note, metadata + body, before, metadata))
    written = []
    try:
        for path, text, before, metadata in updates:
            after = save_note(path, text, before)
            written.append((path, before, after))
    except (OSError, ProjectError) as error:
        for path, before, after in reversed(written):
            try:
                save_note(path, before.decode('utf-8'), after)
            except (OSError, ProjectError) as rollback_error:
                raise ProjectError(f'{error}\nCould not restore {path}: {rollback_error}\n'
                                   'Refresh and check both characters’ links.') from error
        raise
    return updates[0][3], written[0][2]


def linked_character_order(characters: list[Character]) -> list[Character]:
    """Keep connected sets together, with stable name ordering within each set."""
    by_name = {character.name: character for character in characters}
    neighbors = {name: set() for name in by_name}
    for character in characters:
        try:
            metadata, _ = split_note_metadata(read_note(character.note)[0])
            for name in read_linked(metadata):
                if name in by_name and name != character.name:
                    neighbors[character.name].add(name)
                    neighbors[name].add(character.name)
        except (OSError, UnicodeError, ProjectError):
            continue
    key = lambda name: (name.casefold(), name)
    result = []
    visited = set()
    for name in sorted(by_name, key=key):
        if name in visited:
            continue
        pending, component = [name], set()
        while pending:
            member = pending.pop()
            if member in component:
                continue
            component.add(member)
            pending.extend(neighbors[member] - component)
        visited.update(component)
        result.extend(by_name[member] for member in sorted(component, key=key))
    return result

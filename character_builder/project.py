"""Project discovery and loss-resistant UTF-8 note storage."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import shutil

from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtGui import QImageReader


TEMPLATE_SOURCE = Path('/home/cport/MEGA/Character/Nursery/Character Template.md')
TEMPLATE_NAME = 'Character Template.md'
PORTRAIT_SOURCE = Path('/home/cport/MEGA/Character/Nursery/Blenda_NoGM.jpg')
ALT_PICTURES = 'Alt Pictures'


class ProjectError(Exception):
    pass


@dataclass(frozen=True)
class Character:
    image: Path
    note: Path

    @property
    def name(self) -> str:
        return self.image.stem


def image_extensions() -> set[str]:
    return {'.' + bytes(f).decode().lower() for f in QImageReader.supportedImageFormats()} - {
        '.pdf', '.svg', '.svgz'}


def create_character(folder: Path, name: str) -> Path:
    """Copy the starter portrait into a group without replacing any existing file."""
    name = name.strip()
    if (not name or name in ('.', '..') or name.startswith('.') or
            any(char in name for char in ('/', '\\', '\0', '\n', '\r'))):
        raise ProjectError('Enter a character name without slashes, line breaks, or a leading dot.')
    if not folder.is_dir():
        raise ProjectError(f'The group folder does not exist:\n{folder}')
    destination = folder / f'{name}.jpg'
    formats = image_extensions()
    if any(path.stem.casefold() == name.casefold() and
           (path.suffix.lower() in formats or path.suffix.lower() == '.jpg')
           for path in folder.iterdir()):
        raise ProjectError(f'A character named "{name}" already exists in this group.')
    if destination.exists() or destination.is_symlink():
        raise ProjectError(f'The file already exists:\n{destination}')
    try:
        with PORTRAIT_SOURCE.open('rb') as original, destination.open('xb') as output:
            try:
                shutil.copyfileobj(original, output)
            except OSError:
                destination.unlink()
                raise
    except FileExistsError as error:
        raise ProjectError(f'The file already exists:\n{destination}') from error
    except OSError as error:
        raise ProjectError(f'Could not create the character image:\n{error}') from error
    return destination


def rename_character(character: Character, new_name: str) -> Character:
    """Rename a portrait, note, alternate portraits, and metadata references together."""
    new_name = new_name.strip()
    if (not new_name or new_name in ('.', '..') or new_name.startswith('.') or
            any(char in new_name for char in ('/', '\\', '\0', '\n', '\r'))):
        raise ProjectError('Enter a character name without slashes, line breaks, or a leading dot.')
    if new_name == character.name:
        return character
    folder = character.image.parent
    if not character.image.is_file() or not character.note.is_file():
        raise ProjectError('The character portrait or note is missing. Refresh and try again.')
    formats = image_extensions()
    if any(path != character.image and path.stem.casefold() == new_name.casefold() and
           path.suffix.lower() in formats for path in folder.iterdir()):
        raise ProjectError(f'A character named "{new_name}" already exists in this group.')
    renamed = Character(character.image.with_name(new_name + character.image.suffix),
                        character.note.with_name(new_name + character.note.suffix))
    moves = [(character.image, renamed.image), (character.note, renamed.note)]
    moves.extend((path, path.with_name(new_name + path.name[len(character.name):]))
                 for path in alternate_pictures(character))
    for source, target in moves:
        if target != source and (target.exists() or target.is_symlink()):
            raise ProjectError(f'The file already exists:\n{target}')
    updates = []
    for note in character.note.parent.glob('*.md'):
        original = note.read_bytes()
        text = original.decode('utf-8')
        metadata, body = split_note_metadata(text)
        changed = metadata
        for field in ('linked', 'parents', 'children'):
            names = read_relationship(changed, field)
            if character.name in names:
                changed = write_relationship(changed, field,
                                             [new_name if name == character.name else name for name in names])
        if changed != metadata:
            updates.append((note, changed + body, original))
    moved = []
    written = []
    try:
        for source, target in moves:
            source.rename(target)
            moved.append((source, target))
        for path, text, original in updates:
            actual = renamed.note if path == character.note else path
            after = save_note(actual, text, original)
            written.append((actual, original, after))
    except (OSError, ProjectError) as error:
        failures = []
        for path, original, after in reversed(written):
            try:
                save_note(path, original.decode('utf-8'), after)
            except (OSError, ProjectError) as rollback_error:
                failures.append(str(rollback_error))
        for source, target in reversed(moved):
            try:
                target.rename(source)
            except OSError as rollback_error:
                failures.append(str(rollback_error))
        detail = f'\nCould not restore all files: {"; ".join(failures)}' if failures else ''
        raise ProjectError(f'Could not rename character: {error}{detail}') from error
    return renamed


def ensure_alt_pictures(folder: Path) -> Path:
    destination = folder / ALT_PICTURES
    destination.mkdir(exist_ok=True)
    return destination


def alternate_pictures(character: Character) -> list[Path]:
    folder = character.image.parent / ALT_PICTURES
    if not folder.is_dir():
        return []
    pattern = re.compile(re.escape(character.name) + r'([0-9]{2,})$')
    formats = image_extensions()
    pictures = []
    for path in folder.iterdir():
        match = pattern.fullmatch(path.stem)
        if path.is_file() and path.suffix.lower() in formats and match:
            pictures.append((int(match[1]), path.name, path))
    return [path for _, _, path in sorted(pictures)]


def add_alternate_picture(character: Character, source: Path) -> Path:
    """Copy a readable portrait to an unused numbered name, preserving the source."""
    if source.suffix.lower() not in image_extensions() or QImageReader(str(source)).read().isNull():
        raise ProjectError('Choose a supported, readable image file.')
    folder = ensure_alt_pictures(character.image.parent)
    number = 1
    while True:
        stem = f'{character.name}{number:02d}'
        if any(path.stem.casefold() == stem.casefold() for path in folder.iterdir()):
            number += 1
            continue
        destination = folder / (stem + source.suffix.lower())
        try:
            output = destination.open('xb')
        except FileExistsError:
            number += 1
            continue
        try:
            with output, source.open('rb') as original:
                shutil.copyfileobj(original, output)
        except OSError:
            destination.unlink()
            raise
        return destination


def discover_groups(folder: Path) -> list[Path]:
    """Each immediate subfolder is a group; ignore hidden and legacy Notes folders."""
    if not folder.is_dir():
        raise ProjectError(f"The project folder does not exist:\n{folder}")
    return sorted((p for p in folder.iterdir()
                   if p.is_dir() and not p.name.startswith('.') and p.name.casefold() != 'notes'),
                  key=lambda p: (p.name.casefold(), p.name))


def ensure_group_template(folder: Path) -> Path:
    """Seed a missing group template, preserving existing local edits verbatim."""
    template = folder / TEMPLATE_NAME
    if template.is_file():
        return template
    if template.exists():
        raise ProjectError(f'The template path is not a file:\n{template}')
    data = TEMPLATE_SOURCE.read_bytes()
    try:
        with template.open('xb') as file:
            file.write(data)
    except FileExistsError:
        if not template.is_file():
            raise ProjectError(f'The template path is not a file:\n{template}')
    return template


def discover(folder: Path) -> list[Character]:
    """Scan direct children only. Never traverse Notes or modify existing notes."""
    if not folder.is_dir():
        raise ProjectError(f"The project folder does not exist:\n{folder}")
    formats = image_extensions()
    images = sorted((p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in formats),
                    key=lambda p: (p.stem.casefold(), p.name))
    stems: set[str] = set()
    for image in images:
        if image.stem in stems:
            raise ProjectError(f'Two images are named "{image.stem}". Rename one so each portrait has its own Markdown file.')
        stems.add(image.stem)
    template = ensure_group_template(folder)
    ensure_alt_pictures(folder)
    notes = folder / 'Notes'
    notes.mkdir(exist_ok=True)
    characters = [Character(image, notes / f'{image.stem}.md') for image in images]
    template_data = None
    for character in characters:
        if character.note.is_file():
            continue
        if template_data is None:
            template_data = template.read_bytes()
        try:
            with character.note.open('xb') as file:
                file.write(template_data)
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
    """Save reciprocal relationships and co-parent links; roll back partial writes."""
    inverse = {'linked': 'linked', 'children': 'parents', 'parents': 'children'}[field]
    if character == other:
        raise ProjectError('A character cannot link to itself.')
    original_text, original = read_note(character.note)
    if original != expected:
        raise ProjectError('This note changed outside the app. Refresh before changing links.')
    other_text, other_original = read_note(other.note)
    updates = {}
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
        updates[person.note] = (metadata + body, before, metadata)
    if added and field in ('parents', 'children'):
        child = other if field == 'children' else character
        parent = character if field == 'children' else other
        child_metadata = updates[child.note][2]
        # Only existing characters in this group can become co-parent links.
        formats = image_extensions()
        available = {image.stem: Character(image, parent.note.parent / f'{image.stem}.md')
                     for image in parent.image.parent.iterdir()
                     if image.is_file() and image.suffix.lower() in formats}
        co_parents = [available[name] for name in read_relationship(child_metadata, 'parents')
                      if name in available and name != child.name]
        for person in co_parents if len(co_parents) > 1 else []:
            if person.note in updates:
                text, before, _ = updates[person.note]
            else:
                text, before = read_note(person.note)
            metadata, body = split_note_metadata(text)
            names = read_linked(metadata)
            names.extend(other_parent.name for other_parent in co_parents if other_parent != person)
            metadata = write_linked(metadata, names)
            if metadata and not metadata.endswith('\n'):
                metadata += '\n'
            updates[person.note] = (metadata + body, before, metadata)
    written = []
    try:
        for path, (text, before, metadata) in updates.items():
            after = save_note(path, text, before)
            written.append((path, before, after))
    except (OSError, ProjectError) as error:
        for path, before, after in reversed(written):
            try:
                save_note(path, before.decode('utf-8'), after)
            except (OSError, ProjectError) as rollback_error:
                raise ProjectError(f'{error}\nCould not restore {path}: {rollback_error}\n'
                                   'Refresh and check the affected characters’ links.') from error
        raise
    return updates[character.note][2], written[0][2]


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

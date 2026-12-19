import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QColor, QImage, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMenu, QMessageBox

from character_builder.app import MainWindow, NewCharacterDialog, RenameCharacterDialog, SettingsDialog
from character_builder.project import (
    ProjectError, discover, discover_groups, read_birth_year, read_note, save_note,
    linked_character_order, read_linked, set_character_link, split_note_metadata,
    read_metadata_text, write_birth_year, write_linked, read_relationship,
    write_relationship, set_character_relationship,
    alternate_pictures, add_alternate_picture, create_character, rename_character,
)
from character_builder.style import STYLE

APP = QApplication.instance() or QApplication([])
APP.setStyle('Fusion')
APP.setStyleSheet(STYLE)


class ProjectFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.template_source = self.folder / 'default-template.md'
        self.template_source.write_bytes(b'')
        template_patch = patch('character_builder.project.TEMPLATE_SOURCE', self.template_source)
        template_patch.start()
        self.addCleanup(template_patch.stop)

    def image(self, name='Alice.png'):
        image = QImage(100, 140, QImage.Format.Format_RGB32)
        image.fill(QColor('#a6b895'))
        self.assertTrue(image.save(str(self.folder / name)))


class ProjectTests(ProjectFixture):
    def test_rename_moves_character_files_and_updates_relationships(self):
        self.image('Alice.png')
        self.image('Bob.png')
        alice, bob = discover(self.folder)
        alice.note.write_text('---\nlinked: ["Bob"]\nchildren: ["Bob"]\n---\nAlice body')
        bob.note.write_text('---\nlinked: ["Alice"]\nparents: ["Alice"]\n---\nBob body')
        alt = self.folder / 'Alt Pictures' / 'Alice01.png'
        alt.write_bytes(alice.image.read_bytes())
        renamed = rename_character(alice, 'Zoë')
        self.assertEqual(renamed.name, 'Zoë')
        self.assertFalse(alice.image.exists())
        self.assertFalse(alice.note.exists())
        self.assertTrue((self.folder / 'Alt Pictures' / 'Zoë01.png').exists())
        self.assertIn('Alice body', renamed.note.read_text())
        self.assertIn('"Zoë"', bob.note.read_text())
        self.assertNotIn('"Alice"', bob.note.read_text())
        self.assertEqual([c.name for c in discover(self.folder)], ['Bob', 'Zoë'])

    def test_rename_collision_preserves_files(self):
        self.image('Alice.png')
        self.image('Bob.png')
        alice, bob = discover(self.folder)
        original = alice.image.read_bytes()
        with self.assertRaises(ProjectError):
            rename_character(alice, 'bob')
        (self.folder / 'Alt Pictures' / 'Clara01.png').write_bytes(b'existing')
        (self.folder / 'Alt Pictures' / 'Alice01.png').write_bytes(b'alternate')
        with self.assertRaises(ProjectError):
            rename_character(alice, 'Clara')
        self.assertEqual(alice.image.read_bytes(), original)
        self.assertTrue(alice.note.exists())
        self.assertTrue(bob.note.exists())

    def test_rename_restores_files_if_note_update_fails(self):
        self.image('Alice.png')
        self.image('Bob.png')
        alice, bob = discover(self.folder)
        bob.note.write_text('---\nlinked: ["Alice"]\n---\n')
        original = bob.note.read_bytes()
        with patch('character_builder.project.save_note', side_effect=ProjectError('Disk full')):
            with self.assertRaises(ProjectError):
                rename_character(alice, 'Clara')
        self.assertTrue(alice.image.exists())
        self.assertTrue(alice.note.exists())
        self.assertFalse((self.folder / 'Clara.png').exists())
        self.assertEqual(bob.note.read_bytes(), original)

    def test_create_character_copies_portrait_and_preserves_existing_files(self):
        source = self.folder / 'starter.jpg'
        self.image('starter.jpg')
        self.image('Alice.png')
        original = source.read_bytes()
        with patch('character_builder.project.PORTRAIT_SOURCE', source):
            created = create_character(self.folder, '  Zoë  ')
            self.assertEqual(created, self.folder / 'Zoë.jpg')
            self.assertEqual(created.read_bytes(), original)
            for name in ('Alice', 'alice', 'Zoë', '../other', '.hidden', ''):
                with self.subTest(name=name), self.assertRaises(ProjectError):
                    create_character(self.folder, name)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()),
                         ['Alice.png', 'Zoë.jpg', 'default-template.md', 'starter.jpg'])

    def test_alternate_import_numbers_across_formats_and_preserves_sources(self):
        self.image('Mary.jpg')
        self.image('source.png')
        character = next(c for c in discover(self.folder) if c.name == 'Mary')
        source = self.folder / 'source.png'
        before = source.read_bytes()
        first = add_alternate_picture(character, source)
        self.assertEqual(first.name, 'Mary01.png')
        first.rename(first.with_suffix('.jpg'))
        second = add_alternate_picture(character, source)
        self.assertEqual(second.name, 'Mary02.png')
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(second.read_bytes(), before)
        (second.parent / 'Maryland01.png').write_bytes(before)
        (second.parent / 'Mary03.txt').write_text('ignored')
        self.assertEqual([p.name for p in alternate_pictures(character)], ['Mary01.jpg', 'Mary02.png'])
        self.assertEqual([c.name for c in discover(self.folder)], ['Mary', 'source'])

    def test_invalid_alternate_import_leaves_folder_unchanged(self):
        self.image()
        character = discover(self.folder)[0]
        source = self.folder / 'broken.png'
        source.write_bytes(b'not an image')
        with self.assertRaises(ProjectError):
            add_alternate_picture(character, source)
        self.assertEqual(list((self.folder / 'Alt Pictures').iterdir()), [])

    def test_link_metadata_preserves_unicode_other_fields_and_line_endings(self):
        metadata = '---\r\n# Keep this\r\nbirth_year: "0098"\r\ntags: [hero]\r\n---\r\n'
        names = ['Zoë', 'A "quote"', '雪']
        updated = write_linked(metadata, names)
        self.assertEqual(set(read_linked(updated)), set(names))
        self.assertEqual(write_linked(updated, []), metadata)
        self.assertEqual(write_linked(updated, read_linked(updated)), updated)
        with self.assertRaises(ProjectError):
            write_linked('---\nlinked: invalid\n---\n', names)

    def test_reciprocal_link_write_failure_rolls_back_and_conflicts_preserve_files(self):
        self.image('Alice.png')
        self.image('Bob.png')
        alice, bob = discover(self.folder)
        alice.note.write_text('Alice body', encoding='utf-8')
        bob.note.write_text('---\nbirth_year: "1984"\n---\nBob body', encoding='utf-8')
        before = alice.note.read_bytes(), bob.note.read_bytes()
        def fail_second(path, text, expected):
            if path == bob.note:
                raise ProjectError('Disk full')
            return save_note(path, text, expected)
        with patch('character_builder.project.save_note', side_effect=fail_second):
            with self.assertRaises(ProjectError):
                set_character_link(alice, bob, True, before[0])
        self.assertEqual((alice.note.read_bytes(), bob.note.read_bytes()), before)
        with self.assertRaises(ProjectError):
            set_character_link(alice, bob, True, b'stale')
        self.assertEqual((alice.note.read_bytes(), bob.note.read_bytes()), before)

    def test_family_relationships_direction_multiple_parents_and_preservation(self):
        for name in ('Alice', 'Bob', 'Claire'):
            self.image(f'{name}.png')
        alice, bob, claire = discover(self.folder)
        alice.note.write_bytes(b'---\r\n# Keep\r\nlinked: ["Claire"]\r\n---\r\nAlice body')
        bob.note.write_text('Bob body', encoding='utf-8')
        set_character_relationship(alice, bob, True, alice.note.read_bytes(), 'children')
        set_character_relationship(claire, bob, True, claire.note.read_bytes(), 'children')
        metadata, body = split_note_metadata(alice.note.read_bytes().decode())
        self.assertEqual(read_relationship(metadata, 'children'), ['Bob'])
        self.assertEqual(read_relationship(metadata, 'parents'), [])
        self.assertEqual(read_linked(metadata), ['Claire'])
        self.assertIn('# Keep\r\n', metadata)
        self.assertEqual(body, 'Alice body')
        metadata, body = split_note_metadata(bob.note.read_text())
        self.assertEqual(read_relationship(metadata, 'parents'), ['Alice', 'Claire'])
        self.assertEqual(read_relationship(metadata, 'children'), [])
        self.assertEqual(body, 'Bob body')
        # Removal from the Parent side removes the corresponding Child entry.
        set_character_relationship(bob, alice, False, bob.note.read_bytes(), 'parents')
        self.assertEqual(read_relationship(split_note_metadata(alice.note.read_text())[0], 'children'), [])
        self.assertEqual(read_relationship(split_note_metadata(bob.note.read_text())[0], 'parents'), ['Claire'])

    def test_shared_child_links_parents_from_either_direction_and_rolls_back(self):
        for name in ('Alice', 'Bob', 'Claire'):
            self.image(f'{name}.png')
        alice, bob, claire = discover(self.folder)
        set_character_relationship(alice, bob, True, alice.note.read_bytes(), 'children')
        before = {person.note: person.note.read_bytes() for person in (alice, bob, claire)}

        def fail_co_parent(path, text, expected):
            if path == alice.note:
                raise ProjectError('Disk full')
            return save_note(path, text, expected)

        with patch('character_builder.project.save_note', side_effect=fail_co_parent):
            with self.assertRaises(ProjectError):
                set_character_relationship(bob, claire, True, bob.note.read_bytes(), 'parents')
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        set_character_relationship(bob, claire, True, bob.note.read_bytes(), 'parents')
        for person, partner in ((alice, claire), (claire, alice)):
            self.assertEqual(read_linked(split_note_metadata(person.note.read_text())[0]), [partner.name])
        set_character_relationship(bob, claire, False, bob.note.read_bytes(), 'parents')
        self.assertEqual(read_linked(split_note_metadata(alice.note.read_text())[0]), ['Claire'])

    def test_family_failure_conflict_and_invalid_metadata_preserve_notes(self):
        self.image('Alice.png')
        self.image('Bob.png')
        alice, bob = discover(self.folder)
        before = alice.note.read_bytes(), bob.note.read_bytes()
        def fail_second(path, text, expected):
            if path == bob.note:
                raise ProjectError('Disk full')
            return save_note(path, text, expected)
        with patch('character_builder.project.save_note', side_effect=fail_second):
            with self.assertRaises(ProjectError):
                set_character_relationship(alice, bob, True, before[0], 'children')
        self.assertEqual((alice.note.read_bytes(), bob.note.read_bytes()), before)
        for other, expected in ((bob, b'stale'), (alice, before[0])):
            with self.assertRaises(ProjectError):
                set_character_relationship(alice, other, True, expected, 'children')
        bob.note.write_text('---\nparents: invalid\n---\nBob', encoding='utf-8')
        with self.assertRaises(ProjectError):
            set_character_relationship(alice, bob, True, before[0], 'children')
        self.assertEqual(alice.note.read_bytes(), before[0])
        for field in ('children', 'parents'):
            for value in ('invalid', '{}', '[1]'):
                with self.assertRaises(ProjectError):
                    write_relationship(f'---\n{field}: {value}\n---\n', field, ['Bob'])

    def test_linked_tree_components_cycles_and_missing_characters(self):
        for name in ('Alice', 'Bob', 'Claire', 'Dora', 'Eve'):
            self.image(f'{name}.png')
        characters = discover(self.folder)
        for character, names in zip(characters, [['Dora'], [], ['Alice'], ['Claire', 'Missing'], []]):
            character.note.write_text(write_linked('', names), encoding='utf-8')
        self.assertEqual([c.name for c in linked_character_order(characters)],
                         ['Alice', 'Claire', 'Dora', 'Bob', 'Eve'])

    def test_birth_year_preserves_other_front_matter_and_body(self):
        metadata = '---\r\nname: Alice\r\n# Keep this\r\nbirth_year: 0098\r\ntags: [hero]\r\n---\r\n'
        body = '# Alice\n\nHer story.\n'
        self.assertEqual(split_note_metadata(metadata + body), (metadata, body))
        self.assertEqual(read_birth_year(metadata), '0098')
        self.assertEqual(write_birth_year(metadata, '0098'), metadata)
        updated = write_birth_year(metadata, '120 BCE')
        self.assertEqual(updated, metadata.replace('birth_year: 0098', 'birth_year: "120 BCE"'))
        self.assertEqual(read_birth_year(updated), '120 BCE')
        self.assertEqual(write_birth_year(updated, ''), metadata.replace('birth_year: 0098\r\n', ''))

    def test_birth_year_text_round_trips_as_a_quoted_scalar(self):
        for year in ('0098', '120 BCE', 'Unknown', 'a "quote" # comment', "a 'quote'", '雪'):
            with self.subTest(year=year):
                self.assertEqual(read_birth_year(write_birth_year('', year)), year)
        text = '---\nAn unfinished Markdown rule\n'
        self.assertEqual(split_note_metadata(text), ('', text))

    def test_groups_are_direct_sorted_folders_without_creating_notes(self):
        for name in ('Zoë', 'Nursery', 'Notes', '.hidden', 'Detroit'):
            (self.folder / name).mkdir()
        (self.folder / 'Nursery' / 'Nested').mkdir()
        self.image()
        groups = discover_groups(self.folder)
        self.assertEqual([group.name for group in groups], ['Detroit', 'Nursery', 'Zoë'])
        self.assertFalse((self.folder / 'Detroit' / 'Notes').exists())

    def test_discovery_preserves_notes_and_creates_missing(self):
        self.image('Zoë.png')
        self.image('Alice.PNG')
        notes = self.folder / 'Notes'
        notes.mkdir()
        (notes / 'Alice.md').write_text('# Existing\n\nNever replace me.', encoding='utf-8')
        (self.folder / 'ignored.txt').write_text('not an image')
        self.assertEqual([c.name for c in discover(self.folder)], ['Alice', 'Zoë'])
        self.assertEqual((notes / 'Alice.md').read_text(), '# Existing\n\nNever replace me.')
        self.assertEqual((notes / 'Zoë.md').read_bytes(), b'')
        self.assertEqual((self.folder / 'ignored.txt').read_text(), 'not an image')

    def test_empty_project_creates_notes_directory(self):
        self.assertEqual(discover(self.folder), [])
        self.assertTrue((self.folder / 'Notes').is_dir())

    def test_new_notes_copy_template_bytes_and_preserve_existing_notes(self):
        contents = '# Notes\r\n\r\n# Traits\r\n雪 🌿'.encode('utf-8')
        self.template_source.write_bytes(contents)
        self.image('Alice.png')
        discover(self.folder)
        template = self.folder / 'Character Template.md'
        self.assertEqual(template.read_bytes(), contents)
        self.assertEqual((self.folder / 'Notes/Alice.md').read_bytes(), contents)
        updated = b'# Group-specific template\n'
        template.write_bytes(updated)
        self.image('Bob.png')
        discover(self.folder)
        self.assertEqual(template.read_bytes(), updated)
        self.assertEqual((self.folder / 'Notes/Alice.md').read_bytes(), contents)
        self.assertEqual((self.folder / 'Notes/Bob.md').read_bytes(), updated)

    def test_existing_empty_template_and_note_are_preserved_without_source(self):
        self.template_source.unlink()
        (self.folder / 'Character Template.md').write_bytes(b'')
        self.image()
        notes = self.folder / 'Notes'
        notes.mkdir()
        (notes / 'Alice.md').write_bytes(b'')
        discover(self.folder)
        self.assertEqual((notes / 'Alice.md').read_bytes(), b'')
        self.assertEqual((self.folder / 'Character Template.md').read_bytes(), b'')

    def test_missing_template_source_does_not_create_blank_template_or_note(self):
        self.template_source.unlink()
        self.image()
        with self.assertRaises(FileNotFoundError):
            discover(self.folder)
        self.assertFalse((self.folder / 'Character Template.md').exists())
        self.assertFalse((self.folder / 'Notes/Alice.md').exists())

    def test_same_stem_rejected_before_notes_created(self):
        self.image('Alice.png')
        self.image('Alice.jpg')
        with self.assertRaises(ProjectError):
            discover(self.folder)
        self.assertFalse((self.folder / 'Notes').exists())

    def test_atomic_unicode_save_and_conflict(self):
        self.image()
        note = discover(self.folder)[0].note
        self.assertEqual(save_note(note, '# Alice\nこんにちは 🌿', b''), '# Alice\nこんにちは 🌿'.encode())
        text, original = read_note(note)
        self.assertIn('こんにちは', text)
        note.write_text('Edited elsewhere', encoding='utf-8')
        with self.assertRaises(ProjectError):
            save_note(note, 'My draft', original)
        self.assertEqual(note.read_text(), 'Edited elsewhere')

    def test_deleted_note_is_not_silently_overwritten(self):
        self.image()
        note = discover(self.folder)[0].note
        note.unlink()
        with self.assertRaises(ProjectError):
            save_note(note, 'My draft', b'')


class WindowTests(ProjectFixture):
    def setUp(self):
        super().setUp()
        self.root = self.folder
        self.folder = self.root / 'Nursery'
        self.folder.mkdir()
        self.image('Alice.png')
        self.image('Bob.png')
        self.config = QSettings(str(self.root / 'settings.ini'), QSettings.Format.IniFormat)
        self.window = MainWindow(self.root, settings=self.config)
        self.window.show()
        APP.processEvents()
        self.addCleanup(self.dispose)

    def dispose(self):
        self.window.dirty = False
        self.window.refresh_timer.stop()
        self.window.close()
        self.window.deleteLater()
        APP.processEvents()

    def test_new_character_button_creates_and_selects_character(self):
        self.image('starter.jpg')
        source = self.folder / 'starter.jpg'
        before = source.read_bytes()

        def enter_name(dialog):
            self.assertIsInstance(dialog, NewCharacterDialog)
            dialog.name.setText('Clara')
            return QDialog.DialogCode.Accepted

        with patch('character_builder.project.PORTRAIT_SOURCE', source), \
                patch.object(NewCharacterDialog, 'exec', enter_name):
            self.window.new_character_button.click()
        self.assertEqual((self.folder / 'Clara.jpg').read_bytes(), before)
        self.assertEqual(source.read_bytes(), before)
        self.assertEqual(self.window.current.name, 'Clara')
        self.assertTrue((self.folder / 'Notes' / 'Clara.md').exists())

    def test_selected_character_edit_icon_renames_and_stays_selected(self):
        item = self.window.tree.currentItem()
        edit = self.window.edit_character_button
        self.assertEqual(edit.accessibleName(), 'Edit character name')
        self.assertFalse(edit.icon().isNull())
        self.assertIs(edit.parent(), self.window.tree.viewport())
        self.assertTrue(edit.isVisible())
        row = self.window.tree.visualItemRect(item)
        self.assertTrue(row.contains(edit.geometry()))
        self.assertLessEqual(row.right() - edit.geometry().right(), 10)

        def enter_name(dialog):
            self.assertIsInstance(dialog, RenameCharacterDialog)
            dialog.name.setText('Clara')
            return QDialog.DialogCode.Accepted

        with patch.object(RenameCharacterDialog, 'exec', enter_name):
            edit.click()
        self.assertEqual(self.window.current.name, 'Clara')
        self.assertEqual(self.window.title.text(), 'Clara')
        self.assertEqual(self.window.tree.currentItem().data(0, Qt.ItemDataRole.UserRole).name, 'Clara')
        self.assertTrue((self.folder / 'Clara.png').exists())
        self.assertTrue((self.folder / 'Notes/Clara.md').exists())

    def test_open_project_creates_alt_folders_in_every_group(self):
        other = self.root / 'Other'
        other.mkdir()
        self.assertTrue(self.window.open_project(self.root))
        for group in (self.folder, other):
            self.assertTrue((group / 'Alt Pictures').is_dir())
        marker = other / 'Alt Pictures' / 'keep.txt'
        marker.write_text('keep')
        self.assertTrue(self.window.open_project(self.root))
        self.assertEqual(marker.read_text(), 'keep')

    def test_alt_picture_picker_hover_cycle_and_character_switch(self):
        window = self.window
        portrait = window.portrait
        original = window.current.image
        self.image('incoming.jpg')
        source = self.folder / 'incoming.jpg'
        before = source.read_bytes()
        QTest.mouseMove(portrait, QPoint(portrait.width() - 20, 20))
        APP.processEvents()
        self.assertTrue(portrait.add_button.isVisible())
        self.assertFalse(portrait.next_button.isVisible())
        with patch('character_builder.app.QFileDialog.getOpenFileName', return_value=(str(source), '')):
            QTest.mouseClick(portrait.add_button, Qt.MouseButton.LeftButton)
        alternate = self.folder / 'Alt Pictures' / 'Alice01.jpg'
        self.assertEqual(portrait.path, alternate)
        self.assertEqual(source.read_bytes(), before)
        QTest.mouseMove(portrait, QPoint(20, 20))
        APP.processEvents()
        self.assertTrue(portrait.next_button.isVisible())
        QTest.mouseClick(portrait.next_button, Qt.MouseButton.LeftButton)
        self.assertEqual(portrait.path, original)
        QTest.mouseClick(portrait.next_button, Qt.MouseButton.LeftButton)
        self.assertEqual(portrait.path, alternate)
        with patch('character_builder.app.QFileDialog.getOpenFileName', return_value=('', '')):
            window.add_alt_picture()
        self.assertEqual(alternate_pictures(window.current), [alternate])
        window.refresh()
        self.assertEqual(portrait.path, alternate)
        window.tree.setCurrentItem(window.tree.topLevelItem(1))
        self.assertEqual(portrait.paths, [window.current.image])
        window.tree.setCurrentItem(window.tree.topLevelItem(0))
        self.assertEqual(portrait.paths, [original, alternate])
        alternate.unlink()
        window.refresh()
        self.assertEqual(portrait.paths, [original])

    def test_character_text_metadata_autosaves_and_reloads(self):
        window = self.window
        note = window.current.note
        body = '# Alice\nHer story.'
        window.editor.setPlainText(body)
        window.birth_year.setText('0098')
        values = {
            'last_name': 'O’Connor 雪',
            'aka': 'The "Fox" #1',
            'narrator_voice_prompt': 'Warm, measured voice.\nSay "hello" softly.\nKeep a steady pace.',
        }
        window.last_name.setText(values['last_name'])
        window.aka.setText(values['aka'])
        window.narrator_voice_prompt.setPlainText(values['narrator_voice_prompt'])
        window.change_link('Bob', True)
        metadata, saved_body = split_note_metadata(note.read_text())
        self.assertEqual(saved_body, body)
        self.assertEqual(read_birth_year(metadata), '0098')
        self.assertEqual(read_linked(metadata), ['Bob'])
        for key, value in values.items():
            self.assertEqual(read_metadata_text(metadata, key), value)
        window.tree.setCurrentItem(window.tree.topLevelItem(1))
        for field in window.metadata_fields.values():
            text = field.toPlainText() if hasattr(field, 'toPlainText') else field.text()
            self.assertEqual(text, '')
        window.tree.setCurrentItem(window.tree.topLevelItem(0))
        self.assertEqual(window.last_name.text(), values['last_name'])
        self.assertEqual(window.aka.text(), values['aka'])
        self.assertEqual(window.narrator_voice_prompt.toPlainText(), values['narrator_voice_prompt'])
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertEqual(reopened.last_name.text(), values['last_name'])
            self.assertEqual(reopened.aka.text(), values['aka'])
            self.assertEqual(reopened.narrator_voice_prompt.toPlainText(), values['narrator_voice_prompt'])
        finally:
            reopened.close()
            reopened.deleteLater()
        for field in window.metadata_fields.values():
            field.clear()
        metadata, saved_body = split_note_metadata(note.read_text())
        self.assertEqual(saved_body, body)
        self.assertEqual(read_linked(metadata), ['Bob'])
        for key in values:
            self.assertNotIn(f'{key}:', metadata)
        window.clear_character()
        for field in window.metadata_fields.values():
            self.assertFalse(field.isEnabled())

    def test_note_font_shortcuts_persist_without_changing_source(self):
        window = self.window
        editor = window.editor
        source = '# Heading\nA story.'
        editor.setPlainText(source)
        editor.setFocus()
        APP.processEvents()
        initial = editor.font().pixelSize()
        QTest.keyClick(editor, Qt.Key.Key_Plus,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(editor.font().pixelSize(), initial + 1)
        QTest.keyClick(editor, Qt.Key.Key_Equal, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.font().pixelSize(), initial + 2)
        QTest.keyClick(editor, Qt.Key.Key_Minus, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.font().pixelSize(), initial + 1)
        window.set_theme('dark')
        self.assertEqual(editor.font().pixelSize(), initial + 1)
        self.assertEqual(editor.toPlainText(), source)
        stored = QSettings(self.config.fileName(), QSettings.Format.IniFormat)
        reopened = MainWindow(self.root, settings=stored)
        try:
            reopened.show()
            APP.processEvents()
            self.assertEqual(reopened.editor.font().pixelSize(), initial + 1)
            self.assertEqual(reopened.editor.toPlainText(), source)
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_whitespace_shortcut_autosaves_and_is_one_undo_step(self):
        editor = self.window.editor
        source = '🌿  A   story\n\n\nNext\n \nLast'
        editor.setPlainText(source)
        editor.setFocus()
        QTest.keyClick(editor, Qt.Key.Key_Backslash, Qt.KeyboardModifier.ControlModifier)
        cleaned = '🌿 A story\nNext\nLast'
        self.assertEqual(editor.toPlainText(), cleaned)
        self.assertEqual(split_note_metadata(self.window.current.note.read_text())[1], cleaned)
        QTest.keyClick(editor, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.toPlainText(), source)
        self.assertEqual(split_note_metadata(self.window.current.note.read_text())[1], source)
        # Limit cleanup to the selection and preserve surrounding source.
        cursor = editor.textCursor()
        cursor.setPosition(0)
        cursor.setPosition(len('🌿  A   story'.encode('utf-16-le')) // 2,
                           QTextCursor.MoveMode.KeepAnchor)
        editor.setTextCursor(cursor)
        QTest.keyClick(editor, Qt.Key.Key_Backslash, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.toPlainText(), '🌿 A story\n\n\nNext\n \nLast')

    def test_remove_markdown_lists_shortcut_preserves_other_formatting(self):
        editor = self.window.editor
        source = '# Heading\n- 🌿 **One**\n  * Two\n+ [x] Task\n1. Three\n02) Four\nPlain - text\n---'
        expected = '# Heading\n🌿 **One**\n  Two\nTask\nThree\nFour\nPlain - text\n---'
        editor.setPlainText(source)
        editor.setFocus()
        QTest.keyClick(editor, Qt.Key.Key_Slash, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.toPlainText(), expected)
        self.assertEqual(split_note_metadata(self.window.current.note.read_text())[1], expected)
        QTest.keyClick(editor, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(editor.toPlainText(), source)

    def test_child_parent_panels_picker_navigation_removal_and_reopen(self):
        window = self.window
        self.assertTrue(window.parent_box.isHidden())
        self.assertFalse(window.show_parent_button.isHidden())
        window.editor.setPlainText('# Alice\nHer story.')
        window.birth_year.setText('1980')
        window.change_link('Bob', True)
        window.child_picker.search.setText('OB')
        self.assertFalse(window.child_picker.choices.item(0).isHidden())
        window.child_picker.choose_first()
        self.assertEqual(window.child_list.item(0).text(), 'Bob')
        self.assertTrue(window.parent_box.isHidden())
        self.assertFalse(window.child_picker.isEnabled())
        self.assertTrue(window.editor.document().isUndoAvailable())
        self.assertEqual(window.editor.toPlainText(), '# Alice\nHer story.')
        window.open_linked_character(window.child_list.item(0))
        self.assertEqual(window.current.name, 'Bob')
        self.assertFalse(window.parent_box.isHidden())
        self.assertTrue(window.show_parent_button.isHidden())
        self.assertEqual(window.parent_list.item(0).text(), 'Alice')
        self.assertEqual(window.child_list.count(), 0)
        self.assertEqual(window.linked_list.item(0).text(), 'Alice')
        # Navigation also works when the tree displays an age beside the name.
        window.open_linked_character(window.parent_list.item(0))
        self.assertEqual(window.current.name, 'Alice')
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertEqual(reopened.child_list.item(0).text(), 'Bob')
            reopened.open_linked_character(reopened.child_list.item(0))
            self.assertEqual(reopened.parent_list.item(0).text(), 'Alice')
        finally:
            reopened.close()
            reopened.deleteLater()
        window.open_linked_character(window.child_list.item(0))
        position = window.parent_list.visualItemRect(window.parent_list.item(0)).center()
        window.parent_list.customContextMenuRequested.emit(position)
        menu = window.parent_list.findChild(QMenu)
        menu.actions()[0].trigger()
        menu.close()
        self.assertEqual(window.parent_list.count(), 0)
        self.assertTrue(window.parent_box.isHidden())
        window.open_linked_character(window.linked_list.item(0))
        self.assertEqual(window.child_list.count(), 0)
        self.assertTrue(window.child_picker.isEnabled())
        self.assertEqual(window.linked_list.item(0).text(), 'Bob')

    def test_family_tree_nests_children_preserving_rows_selection_and_search(self):
        window = self.window
        alice = window.tree.topLevelItem(0)
        bob = window.tree.topLevelItem(1)
        window.editor.setPlainText('A story with undo history')
        window.child_picker.choose_first()
        self.assertEqual(window.tree.topLevelItemCount(), 1)
        self.assertIs(alice.child(0), bob)
        self.assertIs(window.tree.currentItem(), alice)
        self.assertTrue(alice.isExpanded())
        self.assertEqual(window.tree.indentation(), 10)
        self.assertTrue(window.editor.document().isUndoAvailable())
        window.search.setText('bob')
        self.assertFalse(alice.isHidden())
        self.assertFalse(bob.isHidden())
        self.assertFalse(window.no_matches.isVisible())
        window.open_linked_character(window.child_list.item(0))
        self.assertIs(window.tree.currentItem(), bob)
        window.birth_year.setText('2000')
        self.assertEqual(bob.text(0), f'Bob — {window.year_button.year - 2000}')
        window.change_family('Alice', False, 'parents')
        self.assertIsNone(bob.parent())
        self.assertEqual(window.tree.topLevelItemCount(), 2)
        self.assertIs(window.tree.currentItem(), bob)

    def test_family_tree_grandchildren_reopen_and_external_changes(self):
        self.image('Claire.png')
        window = self.window
        window.refresh()
        window.change_family('Bob', True, 'children')
        window.open_linked_character(window.child_list.item(0))
        window.change_family('Claire', True, 'children')
        bob = window.tree.currentItem()
        self.assertEqual(bob.parent().text(0), 'Alice')
        self.assertEqual(bob.child(0).text(0), 'Claire')
        window.search.setText('claire')
        self.assertTrue(all(not item.isHidden() for item in window.tree_items()))
        reopened = MainWindow(self.root, settings=self.config)
        try:
            alice = reopened.tree.topLevelItem(0)
            self.assertEqual(alice.child(0).child(0).text(0), 'Claire')
        finally:
            reopened.close()
            reopened.deleteLater()
        alice, bob_character, _ = window.characters
        set_character_relationship(alice, bob_character, False, alice.note.read_bytes(), 'children')
        window.refresh()
        self.assertIsNone(bob.parent())
        self.assertEqual(bob.child(0).text(0), 'Claire')
        self.assertIs(window.tree.currentItem(), bob)

    def test_shared_parents_precede_child_and_remain_linked_after_reopening(self):
        self.image('Claire.png')
        window = self.window
        window.refresh()
        window.change_family('Bob', True, 'children')
        window.open_linked_character(window.child_list.item(0))
        bob = window.tree.currentItem()
        window.editor.insertPlainText('Shared child story')
        window.change_family('Claire', True, 'parents')
        self.assertEqual([item.text(0) for item in window.tree_items()], ['Alice', 'Claire', 'Bob'])
        self.assertEqual(window.tree.topLevelItemCount(), 2)
        self.assertEqual(bob.parent().text(0), 'Claire')
        self.assertIs(window.tree.currentItem(), bob)
        self.assertTrue(window.editor.document().isUndoAvailable())
        window.search.setText('bob')
        self.assertTrue(all(not item.isHidden() for item in window.tree_items()))
        window.search.clear()
        window.open_linked_character(window.parent_list.item(0))
        self.assertEqual(window.linked_list.item(0).text(), 'Claire')
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertEqual([item.text(0) for item in reopened.tree_items()], ['Alice', 'Claire', 'Bob'])
            self.assertEqual(reopened.linked_list.item(0).text(), 'Claire')
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_family_tree_multiple_parents_cycles_and_missing_names_keep_all_characters(self):
        self.image('Claire.png')
        window = self.window
        window.refresh()
        window.change_family('Bob', True, 'children')
        window.change_family('Claire', True, 'parents')
        window.open_linked_character(window.child_list.item(0))
        window.change_family('Claire', True, 'children')
        window.change_family('Claire', True, 'parents')
        claire = next(person for person in window.characters if person.name == 'Claire')
        metadata, body = split_note_metadata(claire.note.read_text())
        claire.note.write_text(write_relationship(metadata, 'children', ['Alice', 'Bob', 'Missing']) + body)
        window.refresh()
        self.assertEqual(sorted(item.text(0) for item in window.tree_items()), ['Alice', 'Bob', 'Claire'])
        self.assertEqual(window.current.name, 'Bob')

    def test_manual_parent_box_persists_per_character_and_adds_parent(self):
        window = self.window
        QTest.mouseClick(window.show_parent_button, Qt.MouseButton.LeftButton)
        self.assertFalse(window.parent_box.isHidden())
        self.assertTrue(window.show_parent_button.isHidden())
        self.assertEqual(window.parent_list.count(), 0)
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertFalse(reopened.parent_box.isHidden())
        finally:
            reopened.close()
            reopened.deleteLater()
        window.tree.setCurrentItem(window.tree.topLevelItem(1))
        self.assertTrue(window.parent_box.isHidden())
        window.tree.setCurrentItem(window.tree.topLevelItem(0))
        self.assertFalse(window.parent_box.isHidden())
        window.parent_picker.choose_character(window.parent_picker.choices.item(0))
        self.assertEqual(window.parent_list.item(0).text(), 'Bob')
        self.assertEqual(window.child_list.count(), 0)
        window.open_linked_character(window.parent_list.item(0))
        self.assertEqual(window.child_list.item(0).text(), 'Alice')
        self.assertEqual(window.parent_list.count(), 0)

    def test_remove_empty_parent_box_from_list_and_restore_from_icon(self):
        window = self.window
        window.show_parent_button.click()
        position = window.parent_list.viewport().rect().center()
        window.parent_list.customContextMenuRequested.emit(position)
        menu = window.parent_list.findChild(QMenu)
        self.assertEqual([action.text() for action in menu.actions()], ['Remove Parent list'])
        menu.actions()[0].trigger()
        menu.close()
        self.assertTrue(window.parent_box.isHidden())
        self.assertFalse(window.show_parent_button.isHidden())
        window.refresh()
        self.assertTrue(window.parent_box.isHidden())
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertTrue(reopened.parent_box.isHidden())
            reopened.show_parent_button.click()
            self.assertFalse(reopened.parent_box.isHidden())
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_remove_populated_parent_box_preserves_relationships_and_handles_failure(self):
        window = self.window
        window.editor.setPlainText('Alice story')
        window.change_family('Bob', True, 'parents')
        before = window.current.note.read_bytes()
        bob_before = (self.folder / 'Notes/Bob.md').read_bytes()
        position = window.parent_list.visualItemRect(window.parent_list.item(0)).center()
        window.parent_list.customContextMenuRequested.emit(position)
        menu = window.parent_list.findChild(QMenu)
        self.assertEqual([action.text() for action in menu.actions() if not action.isSeparator()],
                         ['Remove', 'Remove Parent list'])
        menu.close()
        with patch('character_builder.app.save_note', side_effect=ProjectError('Disk full')):
            with patch.object(QMessageBox, 'warning') as warning:
                window.parent_box.customContextMenuRequested.emit(window.parent_box.rect().center())
                menu = window.parent_box.findChild(QMenu)
                menu.actions()[0].trigger()
                menu.close()
                warning.assert_called_once()
        self.assertFalse(window.parent_box.isHidden())
        self.assertEqual(window.current.note.read_bytes(), before)
        # The frame/header menu also removes a populated box without removing parents.
        window.parent_box.customContextMenuRequested.emit(window.parent_box.rect().center())
        menu = window.parent_box.findChildren(QMenu)[-1]
        menu.actions()[0].trigger()
        menu.close()
        self.assertTrue(window.parent_box.isHidden())
        self.assertEqual(read_relationship(window.note_metadata, 'parents'), ['Bob'])
        self.assertEqual(window.editor.toPlainText(), 'Alice story')
        self.assertEqual((self.folder / 'Notes/Bob.md').read_bytes(), bob_before)
        window.refresh()
        self.assertTrue(window.parent_box.isHidden())
        reopened = MainWindow(self.root, settings=self.config)
        try:
            reopened.tree.setCurrentItem(reopened.tree.topLevelItem(0).child(0))
            self.assertTrue(reopened.parent_box.isHidden())
            reopened.show_parent_button.click()
            self.assertEqual(reopened.parent_list.item(0).text(), 'Bob')
            self.assertFalse(reopened.parent_box.isHidden())
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_family_failure_keeps_panel_and_notes_unchanged(self):
        window = self.window
        with patch('character_builder.project.save_note', side_effect=ProjectError('Disk full')):
            with patch.object(QMessageBox, 'warning') as warning:
                window.child_picker.choose_first()
                warning.assert_called_once()
        self.assertEqual(window.child_list.count(), 0)
        self.assertEqual(window.current.note.read_bytes(), b'')
        self.assertEqual((self.folder / 'Notes/Bob.md').read_bytes(), b'')
        with patch('character_builder.app.save_note', side_effect=ProjectError('Disk full')):
            with patch.object(QMessageBox, 'warning') as warning:
                window.show_parent_button.click()
                warning.assert_called_once()
        self.assertTrue(window.parent_box.isHidden())
        self.assertEqual(window.current.note.read_bytes(), b'')

    def test_search_add_reciprocal_links_persist_remove_and_preserve_editor(self):
        window = self.window
        window.editor.setPlainText('# Alice\nHer story.')
        window.birth_year.setText('0098')
        picker = window.link_picker
        self.assertEqual(picker.choices.count(), 1)
        self.assertEqual(picker.choices.item(0).text(), 'Bob')
        QTest.mouseMove(window.title)
        QTest.mouseMove(picker)
        APP.processEvents()
        self.assertTrue(picker.popup.isVisible())
        picker.search.setText('missing')
        self.assertTrue(picker.choices.item(0).isHidden())
        picker.search.setText('OB')
        self.assertFalse(picker.choices.item(0).isHidden())
        item = picker.choices.item(0)
        QTest.mouseClick(picker.choices.viewport(), Qt.MouseButton.LeftButton,
                         pos=picker.choices.visualItemRect(item).center())
        self.assertEqual(window.linked_list.item(0).text(), 'Bob')
        self.assertFalse(picker.popup.isVisible())
        self.assertFalse(picker.isEnabled())
        self.assertEqual(window.current.name, 'Alice')
        self.assertTrue(window.editor.document().isUndoAvailable())
        alice_note = self.folder / 'Notes/Alice.md'
        bob_note = self.folder / 'Notes/Bob.md'
        self.assertEqual(read_linked(split_note_metadata(alice_note.read_text())[0]), ['Bob'])
        self.assertEqual(read_linked(split_note_metadata(bob_note.read_text())[0]), ['Alice'])
        self.assertEqual(read_birth_year(split_note_metadata(alice_note.read_text())[0]), '0098')
        self.assertEqual(split_note_metadata(alice_note.read_text())[1], '# Alice\nHer story.')
        window.open_linked_character(window.linked_list.item(0))
        self.assertEqual(window.current.name, 'Bob')
        self.assertEqual(window.linked_list.item(0).text(), 'Alice')
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertEqual(reopened.linked_list.item(0).text(), 'Bob')
        finally:
            reopened.close()
            reopened.deleteLater()
        position = window.linked_list.visualItemRect(window.linked_list.item(0)).center()
        window.linked_list.customContextMenuRequested.emit(position)
        menu = window.linked_list.findChild(QMenu)
        self.assertTrue(menu.isVisible())
        self.assertEqual([action.text() for action in menu.actions()], ['Remove'])
        menu.actions()[0].trigger()
        menu.close()
        self.assertTrue(window.link_picker.isEnabled())
        self.assertEqual(read_linked(split_note_metadata(alice_note.read_text())[0]), [])
        self.assertEqual(read_linked(split_note_metadata(bob_note.read_text())[0]), [])
        self.assertEqual(window.linked_list.count(), 0)

    def test_link_reorders_tree_and_refreshes_external_links_without_losing_selection(self):
        self.image('Zoe.png')
        window = self.window
        window.refresh()
        window.link_picker.show_picker()
        window.link_picker.search.setText('zo')
        QTest.keyClick(window.link_picker.search, Qt.Key.Key_Return)
        self.assertEqual([window.tree.topLevelItem(i).text(0) for i in range(3)], ['Alice', 'Zoe', 'Bob'])
        self.assertEqual(window.current.name, 'Alice')
        window.linked_list.setCurrentRow(0)
        window.change_link(window.linked_list.currentItem().text(), False)
        self.assertEqual([window.tree.topLevelItem(i).text(0) for i in range(3)], ['Alice', 'Bob', 'Zoe'])
        note = self.folder / 'Notes/Zoe.md'
        note.write_text(write_linked('', ['Alice']), encoding='utf-8')
        window.refresh()
        self.assertEqual([window.tree.topLevelItem(i).text(0) for i in range(3)], ['Alice', 'Zoe', 'Bob'])
        self.assertEqual(window.current.name, 'Alice')

    def test_link_picker_scrolls_and_dismisses_outside(self):
        picker = self.window.link_picker
        picker.set_characters([f'Character {i:02}' for i in range(40)])
        picker.show_picker()
        APP.processEvents()
        bar = picker.choices.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(bar.maximum())
        self.assertTrue(picker.choices.visualItemRect(picker.choices.item(39)).intersects(
            picker.choices.viewport().rect()))
        QTest.mouseMove(picker.search)
        for _ in range(4):
            picker.check_pointer()
        self.assertTrue(picker.popup.isVisible())
        QTest.mouseMove(self.window.title)
        for _ in range(3):
            picker.check_pointer()
        self.assertFalse(picker.popup.isVisible())
        self.assertFalse(picker.dismiss_timer.isActive())

    def test_remove_menu_targets_clicked_name_and_ignores_empty_space(self):
        self.image('Zoe.png')
        window = self.window
        window.refresh()
        window.change_link('Bob', True)
        window.change_link('Zoe', True)
        window.linked_list.setCurrentRow(0)
        position = window.linked_list.visualItemRect(window.linked_list.item(1)).center()
        window.linked_list.customContextMenuRequested.emit(position)
        menu = window.linked_list.findChild(QMenu)
        menu.actions()[0].trigger()
        menu.close()
        self.assertEqual([window.linked_list.item(i).text()
                          for i in range(window.linked_list.count())], ['Bob'])
        self.assertEqual(read_linked(split_note_metadata(
            (self.folder / 'Notes/Zoe.md').read_text())[0]), [])
        with patch('character_builder.app.QMenu') as menu_class:
            window.linked_list.customContextMenuRequested.emit(
                window.linked_list.viewport().rect().bottomRight())
            menu_class.assert_not_called()

    def test_link_failure_keeps_both_notes_and_panel_unchanged(self):
        window = self.window
        with patch('character_builder.project.save_note', side_effect=ProjectError('Disk full')):
            with patch.object(QMessageBox, 'warning') as warning:
                window.link_picker.choose_character(window.link_picker.choices.item(0))
                warning.assert_called_once()
        self.assertEqual(window.linked_list.count(), 0)
        self.assertEqual(window.current.note.read_bytes(), b'')
        self.assertEqual((self.folder / 'Notes/Bob.md').read_bytes(), b'')

    def test_switch_saves_and_reloads_correct_notes(self):
        self.assertEqual(self.window.current.name, 'Alice')
        self.window.editor.setPlainText('# Alice\nA brave explorer.')
        self.window.tree.setCurrentItem(self.window.tree.topLevelItem(1))
        self.assertEqual(self.window.current.name, 'Bob')
        self.assertEqual((self.folder / 'Notes/Alice.md').read_text(), '# Alice\nA brave explorer.')
        self.window.editor.setPlainText('Bob’s story')
        self.window.tree.setCurrentItem(self.window.tree.topLevelItem(0))
        self.assertEqual(self.window.editor.toPlainText(), '# Alice\nA brave explorer.')
        self.assertEqual((self.folder / 'Notes/Bob.md').read_text(), 'Bob’s story')

    def test_birth_year_autosaves_and_follows_selected_character(self):
        self.window.editor.setPlainText('# Alice\nHer story.')
        self.window.birth_year.setText('0098')
        alice_note = self.window.current.note
        self.assertEqual(alice_note.read_text(), '---\nbirth_year: "0098"\n---\n# Alice\nHer story.')
        self.window.tree.setCurrentItem(self.window.tree.topLevelItem(1))
        self.assertEqual(self.window.birth_year.text(), '')
        self.window.birth_year.setText('120 BCE')
        self.window.tree.setCurrentItem(self.window.tree.topLevelItem(0))
        self.assertEqual(self.window.birth_year.text(), '0098')
        self.assertEqual(self.window.editor.toPlainText(), '# Alice\nHer story.')
        self.window.editor.setPlainText('Updated notes')
        self.assertIn('birth_year: "0098"', alice_note.read_text())
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertEqual(reopened.birth_year.text(), '0098')
            self.assertEqual(reopened.editor.toPlainText(), 'Updated notes')
        finally:
            reopened.close()
            reopened.deleteLater()
        self.window.birth_year.clear()
        self.assertNotIn('birth_year:', alice_note.read_text())
        self.window.clear_character()
        self.assertEqual(self.window.birth_year.text(), '')
        self.assertFalse(self.window.birth_year.isEnabled())

    def test_birth_year_external_conflict_keeps_draft_and_blocks_switch(self):
        note = self.window.current.note
        note.write_text('External edit', encoding='utf-8')
        self.window.birth_year.setText('1984')
        self.assertTrue(self.window.dirty)
        with patch.object(QMessageBox, 'warning'):
            self.window.tree.setCurrentItem(self.window.tree.topLevelItem(1))
        self.assertEqual(self.window.current.name, 'Alice')
        self.assertEqual(self.window.birth_year.text(), '1984')
        self.assertEqual(note.read_text(), 'External edit')

    def test_tree_age_updates_with_birth_year_current_year_and_selection(self):
        self.window.set_current_year(2026)
        self.window.birth_year.setText('2000')
        alice = self.window.tree.topLevelItem(0)
        bob = self.window.tree.topLevelItem(1)
        self.assertEqual(alice.text(0), 'Alice — 26')
        self.assertEqual(bob.text(0), 'Bob')
        self.assertEqual(self.window.title.text(), 'Alice')
        self.assertFalse(any(label.accessibleName() == 'Character age'
                             for label in self.window.findChildren(QLabel)))
        calendar = self.window.year_button
        calendar.choose_year(calendar.model.index(2030 - calendar.model.first_year))
        self.assertEqual(alice.text(0), 'Alice — 30')
        self.window.birth_year.setText('2001')
        self.assertEqual(alice.text(0), 'Alice — 29')
        self.window.tree.setCurrentItem(bob)
        self.assertEqual(alice.text(0), 'Alice — 29')
        self.window.birth_year.setText('2030')
        self.assertEqual(bob.text(0), 'Bob — 0')
        self.window.set_current_year(2031)
        self.assertEqual(alice.text(0), 'Alice — 30')
        self.assertEqual(bob.text(0), 'Bob — 1')
        self.window.tree.setCurrentItem(alice)
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertEqual(reopened.tree.topLevelItem(0).text(0), 'Alice — 30')
            self.assertEqual(reopened.tree.topLevelItem(1).text(0), 'Bob — 1')
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_tree_age_omitted_without_a_numeric_birth_year(self):
        self.window.set_current_year(100)
        alice = self.window.tree.topLevelItem(0)
        self.window.birth_year.setText('-20')
        self.assertEqual(alice.text(0), 'Alice — 120')
        for value in ('', 'Unknown', '120 BCE', '2000.5'):
            self.window.birth_year.setText(value)
            self.assertEqual(alice.text(0), 'Alice')
        self.window.birth_year.setText('80')
        self.window.clear_character()
        self.assertEqual(alice.text(0), 'Alice — 20')

    def test_tree_age_refreshes_external_notes_for_unselected_characters(self):
        self.window.set_current_year(2026)
        bob = self.window.tree.topLevelItem(1)
        note = self.folder / 'Notes/Bob.md'
        note.write_text('---\nbirth_year: "2000"\n---\nBob’s story')
        self.window.refresh()
        self.assertEqual(bob.text(0), 'Bob — 26')
        self.assertEqual(self.window.current.name, 'Alice')
        note.write_text('---\nbirth_year: Unknown\n---\nBob’s story')
        self.window.refresh()
        self.assertEqual(bob.text(0), 'Bob')
        note.write_bytes(b'\xff')
        self.window.refresh()
        self.assertEqual(bob.text(0), 'Bob')

    def test_calendar_hover_scroll_selection_and_persistence(self):
        from PySide6.QtCore import QPoint, QPointF
        from PySide6.QtGui import QEnterEvent, QWheelEvent

        calendar = self.window.year_button
        self.assertGreater(calendar.x(), self.window.open_folder.x())
        self.assertFalse(calendar.icon().pixmap(20, 20).isNull())
        APP.sendEvent(calendar, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(calendar.mapToGlobal(QPoint(5, 5)))))
        self.assertTrue(calendar.popup.isVisible())
        self.assertEqual(calendar.years.currentIndex().data(), str(calendar.year))
        bar = calendar.years.verticalScrollBar()
        previous = bar.value()
        viewport = calendar.years.viewport()
        position = QPointF(viewport.rect().center())
        wheel = QWheelEvent(position, QPointF(viewport.mapToGlobal(viewport.rect().center())),
                            QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                            Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
        APP.sendEvent(viewport, wheel)
        self.assertGreater(bar.value(), previous)
        selected = calendar.model.index(calendar.year + 3 - calendar.model.first_year)
        calendar.years.scrollTo(selected)
        APP.processEvents()
        QTest.mouseClick(viewport, Qt.MouseButton.LeftButton,
                         pos=calendar.years.visualRect(selected).center())
        self.assertFalse(calendar.popup.isVisible())
        self.assertEqual(self.config.value('current_year', type=int), calendar.year)
        self.assertIn(str(calendar.year), calendar.toolTip())
        reopened = MainWindow(self.root, settings=self.config)
        try:
            self.assertEqual(reopened.year_button.year, calendar.year)
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_calendar_rolls_in_both_directions_and_dismisses_on_leave(self):
        calendar = self.window.year_button
        calendar.show_years()
        first, last = calendar.model.first_year, calendar.model.last_year
        bar = calendar.years.verticalScrollBar()
        bar.setValue(bar.maximum())
        self.assertGreater(calendar.model.last_year, last)
        bar.setValue(0)
        self.assertLess(calendar.model.first_year, first)
        with patch('character_builder.app.QCursor.pos', return_value=calendar.popup.mapToGlobal(calendar.popup.rect().center())):
            for _ in range(4):
                calendar.check_pointer()
            self.assertTrue(calendar.popup.isVisible())
        with patch('character_builder.app.QCursor.pos', return_value=self.window.editor.mapToGlobal(self.window.editor.rect().center())):
            for _ in range(3):
                calendar.check_pointer()
        self.assertFalse(calendar.popup.isVisible())

    def add_group(self, name='Retro'):
        group = self.root / name
        group.mkdir()
        image = QImage(str(self.folder / 'Alice.png'))
        self.assertTrue(image.save(str(group / 'Alice.png')))
        return group

    def test_project_seeds_all_group_templates_and_preserves_them_on_refresh(self):
        group = self.add_group()
        contents = b'# Default template\n'
        self.template_source.write_bytes(contents)
        self.assertTrue(self.window.open_project(self.root))
        self.assertEqual((group / 'Character Template.md').read_bytes(), contents)
        local = b'# Retro template\n'
        (group / 'Character Template.md').write_bytes(local)
        self.template_source.write_bytes(b'# Changed default\n')
        self.window.refresh()
        self.assertEqual((group / 'Character Template.md').read_bytes(), local)
        self.assertEqual((self.folder / 'Character Template.md').read_bytes(), b'')
        self.window.group_combo.setCurrentIndex(1)
        self.assertEqual((group / 'Notes/Alice.md').read_bytes(), local)

    def test_refresh_seeds_new_image_notes_from_current_group_template(self):
        contents = '# Group notes\n\n# Traits\n雪'.encode('utf-8')
        (self.folder / 'Character Template.md').write_bytes(contents)
        self.image('Claire.png')
        self.window.refresh()
        self.assertEqual((self.folder / 'Notes/Claire.md').read_bytes(), contents)
        self.assertEqual((self.folder / 'Notes/Alice.md').read_bytes(), b'')

    def test_watcher_uses_unselected_group_template_for_added_images(self):
        group = self.add_group()
        self.window.refresh()
        self.assertIn(str(group), self.window.watcher.directories())
        contents = b'# Retro notes\n'
        (group / 'Character Template.md').write_bytes(contents)
        QImage(str(self.folder / 'Alice.png')).save(str(group / 'Claire.png'))
        QTest.qWait(600)
        self.assertEqual((group / 'Notes/Claire.md').read_bytes(), contents)
        self.assertEqual(self.window.group, self.folder)

    def test_group_switch_saves_isolates_notes_and_remembers_selection(self):
        group = self.add_group()
        self.window.refresh()
        self.assertEqual(self.window.group_combo.currentText(), 'Nursery')
        self.assertEqual(self.window.group_combo.count(), 2)
        self.assertFalse((group / 'Notes').exists())
        self.window.editor.setPlainText('Nursery Alice')
        self.window.search.setText('Bob')
        self.window.group_combo.setCurrentIndex(1)
        self.assertEqual(self.window.group, group)
        self.assertEqual(self.window.current.image, group / 'Alice.png')
        self.assertEqual(self.window.editor.toPlainText(), '')
        self.assertEqual(self.window.search.text(), '')
        self.assertEqual((self.folder / 'Notes/Alice.md').read_text(), 'Nursery Alice')
        self.window.editor.setPlainText('Retro Alice')
        self.window.group_combo.setCurrentIndex(0)
        self.assertEqual((group / 'Notes/Alice.md').read_text(), 'Retro Alice')
        self.assertEqual(self.window.editor.toPlainText(), 'Nursery Alice')
        self.window.group_combo.setCurrentIndex(1)
        self.assertEqual(self.config.value('group'), str(group))
        reopened = MainWindow(settings=self.config)
        try:
            self.assertEqual(reopened.project, self.root)
            self.assertEqual(reopened.group, group)
            self.assertEqual(reopened.editor.toPlainText(), 'Retro Alice')
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_failed_save_blocks_group_switch(self):
        self.add_group()
        self.window.refresh()
        with patch('character_builder.app.save_note', side_effect=ProjectError('Disk full')):
            self.window.editor.setPlainText('Keep my draft')
            with patch.object(QMessageBox, 'warning'):
                self.window.group_combo.setCurrentIndex(1)
        self.assertEqual(self.window.group, self.folder)
        self.assertEqual(self.window.group_combo.currentText(), 'Nursery')
        self.assertEqual(self.window.editor.toPlainText(), 'Keep my draft')
        self.assertTrue(self.window.dirty)

    def test_invalid_group_keeps_current_group(self):
        group = self.add_group()
        QImage(str(group / 'Alice.png')).save(str(group / 'Alice.jpg'))
        self.window.refresh()
        with patch.object(QMessageBox, 'warning') as warning:
            self.window.group_combo.setCurrentIndex(1)
            warning.assert_called_once()
        self.assertEqual(self.window.group, self.folder)
        self.assertEqual(self.window.group_combo.currentText(), 'Nursery')
        self.assertFalse((group / 'Notes').exists())

    def test_hover_opens_group_choices(self):
        from PySide6.QtGui import QEnterEvent
        from PySide6.QtCore import QPointF
        combo = self.window.group_combo
        combo.hidePopup()
        APP.sendEvent(combo, QEnterEvent(QPointF(5, 5), QPointF(5, 5), QPointF(5, 5)))
        self.assertTrue(combo.view().isVisible())
        combo.hidePopup()

    def test_group_menu_stays_open_inside_and_closes_when_pointer_leaves(self):
        combo = self.window.group_combo
        combo.hidePopup()
        with patch('character_builder.app.QCursor.pos', return_value=combo.mapToGlobal(combo.rect().center())):
            combo.showPopup()
            QTest.qWait(100)
            self.assertTrue(combo.view().isVisible())
        popup = combo.view().window()
        with patch('character_builder.app.QCursor.pos', return_value=popup.mapToGlobal(popup.rect().center())):
            QTest.qWait(100)
            self.assertTrue(combo.view().isVisible())
        with patch('character_builder.app.QCursor.pos', return_value=self.window.editor.mapToGlobal(self.window.editor.rect().center())):
            QTest.qWait(100)
            self.assertFalse(combo.view().isVisible())

    def test_refresh_updates_group_folders_and_handles_removed_group(self):
        group = self.add_group()
        self.window.refresh()
        self.window.group_combo.setCurrentIndex(1)
        import shutil
        shutil.rmtree(group)
        self.window.refresh()
        self.assertEqual(self.window.group, self.folder)
        self.assertEqual(self.window.group_combo.count(), 1)
        self.assertIn(str(self.root), self.window.watcher.directories())
        self.assertIn(str(self.folder), self.window.watcher.directories())

    def test_each_edit_saves_immediately_and_preserves_cursor_and_undo(self):
        self.window.editor.setFocus()
        text = 'A quiet story'
        for index, character in enumerate(text, 1):
            QTest.keyClicks(self.window.editor, character)
            self.assertFalse(self.window.dirty)
            self.assertEqual((self.folder / 'Notes/Alice.md').read_text(), text[:index])
        self.assertTrue(self.window.editor.document().isUndoAvailable())
        self.assertEqual(self.window.editor.textCursor().position(), len(text))

    def test_formatting_and_theme_changes_do_not_save_or_change_source(self):
        source = ('# Alice\n😀 *brave* and **kind**\n- Explorer\n'
                  '```python\nx = 1\n```\n'
                  '| Trait | Value |\n| --- | --- |\n| Age | 23 |\nBody')
        note = self.window.current.note
        note.write_text(source, encoding='utf-8')
        self.window.refresh()
        APP.processEvents()
        before = note.stat().st_mtime_ns
        editor = self.window.editor
        undo_steps = editor.document().availableUndoSteps()
        for line in range(editor.document().blockCount()):
            editor.setTextCursor(QTextCursor(editor.document().findBlockByNumber(line)))
        self.window.set_theme('dark')
        self.window.set_theme('light')
        QTest.qWait(750)
        self.assertFalse(self.window.dirty)
        self.assertEqual(editor.toPlainText(), source)
        self.assertEqual(note.read_text(encoding='utf-8'), source)
        self.assertEqual(note.stat().st_mtime_ns, before)
        self.assertEqual(editor.document().availableUndoSteps(), undo_steps)
        heading_formats = editor.document().firstBlock().layout().formats()
        self.assertGreater(heading_formats[-1].format.fontPointSize(), 12)

    def test_styled_edits_autosave_and_undo_keeps_markdown(self):
        editor = self.window.editor
        editor.setPlainText('# Alice\n- Brave')
        editor.moveCursor(QTextCursor.MoveOperation.End)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        QTest.keyClicks(editor, '**Kind**')
        expected = '# Alice\n- Brave\n- **Kind**'
        self.window.set_theme('dark')
        self.assertFalse(self.window.dirty)
        self.assertEqual(self.window.current.note.read_text(), expected)
        editor.undo()
        self.assertFalse(self.window.dirty)
        self.assertNotEqual(editor.toPlainText(), expected)
        self.assertEqual(self.window.current.note.read_text(), editor.toPlainText())
        editor.redo()
        self.assertFalse(self.window.dirty)
        self.assertEqual(editor.toPlainText(), expected)
        self.assertEqual(self.window.current.note.read_text(), expected)

    def test_conflict_keeps_draft_and_prevents_switch(self):
        (self.folder / 'Notes/Alice.md').write_text('External change')
        self.window.editor.setPlainText('My precious draft')
        with patch.object(QMessageBox, 'warning') as warning:
            self.window.tree.setCurrentItem(self.window.tree.topLevelItem(1))
            warning.assert_called_once()
        self.assertEqual(self.window.current.name, 'Alice')
        self.assertEqual(self.window.tree.currentItem().text(0), 'Alice')
        self.assertEqual(self.window.editor.toPlainText(), 'My precious draft')
        self.assertTrue(self.window.dirty)
        self.assertEqual((self.folder / 'Notes/Alice.md').read_text(), 'External change')

    def test_close_saves(self):
        self.window.editor.setPlainText('Save on close')
        self.assertTrue(self.window.close())
        self.assertEqual((self.folder / 'Notes/Alice.md').read_text(), 'Save on close')

    def test_right_panel_visible_by_default_and_keeps_notes_visible(self):
        self.window.editor.setPlainText('Keep these notes')
        self.assertTrue(self.window.right_panel.isVisible())
        self.assertTrue(self.window.portrait.isVisible())
        self.assertTrue(self.window.notes_card.isVisible())
        self.assertTrue(self.window.editor.isVisible())
        self.assertIs(self.window.outer_split.widget(2), self.window.right_panel)
        self.assertGreater(self.window.right_panel.x(), self.window.outer_split.widget(1).x())
        self.assertEqual(self.window.top_buttons, (self.window.minimize_button,
                                                 self.window.maximize_button,
                                                 self.window.close_button))
        self.assertEqual(self.window.editor.toPlainText(), 'Keep these notes')

    def test_portrait_fits_panel_width_and_lower_fields_scroll_into_view(self):
        window = self.window
        window.resize(1000, 650)
        APP.processEvents()
        portrait = window.portrait
        self.assertAlmostEqual((portrait.height() - 2) / (portrait.width() - 2), 1.4, delta=0.01)
        initial_width = portrait.width()
        window.outer_split.moveSplitter(window.outer_split.width() - 400, 2)
        APP.processEvents()
        self.assertGreater(portrait.width(), initial_width)
        self.assertAlmostEqual((portrait.height() - 2) / (portrait.width() - 2), 1.4, delta=0.01)
        scroll = window.right_panel
        self.assertGreater(scroll.verticalScrollBar().maximum(), 0)
        field = window.narrator_voice_prompt
        self.assertGreater(field.mapTo(scroll.viewport(), field.rect().bottomLeft()).y(),
                           scroll.viewport().height())
        scroll.ensureWidgetVisible(field)
        APP.processEvents()
        self.assertTrue(scroll.viewport().rect().contains(
            field.mapTo(scroll.viewport(), field.rect().center())))

    def test_panel_widths_save_on_drag_and_restore_after_reopening(self):
        self.window.outer_split.moveSplitter(310, 1)
        self.window.outer_split.moveSplitter(self.window.outer_split.width() - 310, 2)
        APP.processEvents()
        widths = self.window.outer_split.sizes()
        window_size = self.window.size()
        stored = QSettings(self.config.fileName(), QSettings.Format.IniFormat)
        self.assertEqual(stored.value('panel_state'), self.window.outer_split.saveState())
        self.assertTrue(self.window.close())
        reopened = MainWindow(self.root, settings=stored)
        try:
            # Offscreen geometry restoration clamps to the virtual screen.
            reopened.resize(window_size)
            reopened.show()
            APP.processEvents()
            self.assertEqual(reopened.outer_split.sizes(), widths)
            self.assertTrue(reopened.right_panel.isVisible())
        finally:
            reopened.close()
            reopened.deleteLater()

    def test_top_window_controls(self):
        self.window.maximize_button.click()
        APP.processEvents()
        self.assertTrue(self.window.isMaximized())
        self.assertEqual(self.window.maximize_button.toolTip(), 'Restore')
        self.window.maximize_button.click()
        APP.processEvents()
        self.assertFalse(self.window.isMaximized())
        self.window.minimize_button.click()
        self.assertTrue(self.window.isMinimized())
        self.window.showNormal()
        for theme in ('dark', 'light'):
            self.window.set_theme(theme)
            for control in self.window.top_buttons:
                self.assertFalse(control.icon().pixmap(18, 18).isNull())

    def test_top_close_control_respects_save_failure(self):
        with patch('character_builder.app.save_note', side_effect=ProjectError('Disk full')):
            self.window.editor.setPlainText('Keep my draft')
            with patch.object(QMessageBox, 'warning'):
                self.window.close_button.click()
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.dirty)
        self.window.close_button.click()
        self.assertFalse(self.window.isVisible())
        self.assertEqual(self.window.current.note.read_text(), 'Keep my draft')

    def test_failed_save_blocks_close(self):
        with patch('character_builder.app.save_note', side_effect=ProjectError('Disk full')):
            self.window.editor.setPlainText('Keep me')
            with patch.object(QMessageBox, 'warning'):
                self.assertFalse(self.window.close())
        self.assertEqual(self.window.editor.toPlainText(), 'Keep me')

    def test_failed_autosave_keeps_text_and_next_edit_retries(self):
        with patch('character_builder.app.save_note', side_effect=ProjectError('Disk full')):
            with patch.object(QMessageBox, 'warning') as warning:
                self.window.editor.setPlainText('Keep my draft')
                warning.assert_not_called()
        self.assertTrue(self.window.dirty)
        self.assertEqual(self.window.current.note.read_text(), '')
        self.assertIn('Not saved', self.window.save_status.text())
        self.assertEqual(self.window.save_status.toolTip(), 'Disk full')
        self.window.editor.moveCursor(QTextCursor.MoveOperation.End)
        QTest.keyClicks(self.window.editor, '!')
        self.assertFalse(self.window.dirty)
        self.assertEqual(self.window.current.note.read_text(), 'Keep my draft!')
        self.assertEqual(self.window.save_status.toolTip(), '')

    def test_search_and_external_refresh(self):
        self.window.search.setText('BOB')
        self.assertTrue(self.window.tree.topLevelItem(0).isHidden())
        self.assertFalse(self.window.tree.topLevelItem(1).isHidden())
        self.window.search.clear()
        (self.folder / 'Notes/Alice.md').write_text('# External heading\n\nHello')
        self.window.refresh()
        self.assertEqual(self.window.editor.toPlainText(), '# External heading\n\nHello')
        self.image('Carol.webp')
        self.window.refresh()
        self.assertEqual(self.window.tree.topLevelItemCount(), 3)
        self.assertTrue((self.folder / 'Notes/Carol.md').exists())

    def test_folder_selection_persists_and_empty_project(self):
        other = self.folder / 'Other'
        other.mkdir()
        self.window.editor.setPlainText('Save before project switch')
        self.assertTrue(self.window.open_project(other))
        self.assertEqual((self.folder / 'Notes/Alice.md').read_text(), 'Save before project switch')
        self.assertIsNone(self.window.current)
        self.assertFalse(self.window.editor.isEnabled())
        self.assertEqual(self.window.group_combo.count(), 0)
        self.assertFalse(self.window.group_combo.isEnabled())
        self.assertFalse((other / 'Notes').exists())
        self.assertEqual(self.config.value('project'), str(other))
        dialog = SettingsDialog(other, self.window)
        self.assertEqual(dialog.folder.text(), str(other))
        dialog.deleteLater()


if __name__ == '__main__':
    unittest.main()

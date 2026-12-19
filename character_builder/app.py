from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
import sys

from PySide6.QtCore import (
    QAbstractListModel, QEvent, QFileSystemWatcher, QModelIndex, QPoint, QSettings,
    QSize, Qt, QTimer, QUrl, Signal,
)
from PySide6.QtGui import (
    QColor, QCursor, QDesktopServices, QIcon, QImageReader, QKeySequence,
    QPainter, QPainterPath, QPalette, QPixmap, QShortcut,
)
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QHBoxLayout,
    QAbstractItemView, QLabel, QLineEdit, QListView, QListWidget, QMainWindow, QMenu, QMessageBox, QPushButton,
    QPlainTextEdit, QScrollArea, QSizePolicy, QSplitter, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .project import (
    Character, ProjectError, discover, discover_groups, ensure_group_template, read_birth_year, read_note,
    linked_character_order, read_linked, save_note, set_character_link, split_note_metadata, write_birth_year,
    read_metadata_text, write_metadata_text, read_relationship, set_character_relationship,
    ensure_alt_pictures, alternate_pictures, add_alternate_picture, create_character, rename_character,
    image_extensions,
)
from .style import markdown_theme, theme_palette, theme_stylesheet
from .markdown_editor import MarkdownHighlighter, NoteEditor

EXAMPLE = Path('/home/cport/MEGA/Character')


class GroupComboBox(QComboBox):
    """Offer group choices on hover as well as by click or keyboard."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pointer_inside = False
        self.dismiss_timer = QTimer(self)
        self.dismiss_timer.setInterval(80)
        self.dismiss_timer.timeout.connect(self.check_pointer)

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.isEnabled() and self.count() and not self.view().isVisible():
            self.showPopup()

    def contains_pointer(self):
        position = QCursor.pos()
        popup = self.view().window()
        return (self.rect().contains(self.mapFromGlobal(position)) or
                (popup.isVisible() and popup.rect().contains(popup.mapFromGlobal(position))))

    def showPopup(self):
        super().showPopup()
        self.pointer_inside = self.contains_pointer()
        self.dismiss_timer.start()

    def hidePopup(self):
        self.dismiss_timer.stop()
        super().hidePopup()

    def check_pointer(self):
        if not self.view().isVisible():
            self.dismiss_timer.stop()
        elif self.contains_pointer():
            self.pointer_inside = True
        elif self.pointer_inside:
            self.hidePopup()


class LinkPickerButton(QPushButton):
    characterChosen = Signal(str)

    def __init__(self, parent=None, relation='link'):
        super().__init__('+', parent)
        self.setObjectName('linkPickerButton')
        self.setAccessibleName('Link a character' if relation == 'link' else f'Add a {relation}')
        self.setToolTip(self.accessibleName())
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(28, 28)
        self.popup = QFrame(self, Qt.WindowType.Popup)
        self.popup.setObjectName('linkPickerPopup')
        self.popup.setAccessibleName(f'Choose a character to {relation}')
        layout = QVBoxLayout(self.popup)
        layout.setContentsMargins(10, 10, 10, 10)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search characters…')
        self.search.setAccessibleName(f'Search characters to {relation}')
        self.choices = QListWidget()
        self.choices.setAccessibleName(f'Characters available to {relation}')
        self.choices.setMinimumHeight(180)
        self.choices.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        layout.addWidget(self.search)
        layout.addWidget(self.choices)
        self.search.textChanged.connect(self.filter_choices)
        self.search.returnPressed.connect(self.choose_first)
        self.choices.itemClicked.connect(self.choose_character)
        self.choices.itemActivated.connect(self.choose_character)
        self.clicked.connect(self.show_picker)
        self.dismiss_timer = QTimer(self)
        self.dismiss_timer.setInterval(100)
        self.dismiss_timer.timeout.connect(self.check_pointer)
        self.outside_ticks = 0

    def set_characters(self, names):
        self.popup.hide()
        self.dismiss_timer.stop()
        self.search.clear()
        self.choices.clear()
        self.choices.addItems(names)

    def filter_choices(self, text):
        for row in range(self.choices.count()):
            item = self.choices.item(row)
            item.setHidden(text.casefold() not in item.text().casefold())

    def enterEvent(self, event):
        super().enterEvent(event)
        self.show_picker()

    def show_picker(self):
        if not self.isEnabled() or self.popup.isVisible():
            return
        self.search.clear()
        self.popup.resize(280, 260)
        position = self.mapToGlobal(QPoint(self.width() - self.popup.width(), self.height()))
        available = self.screen().availableGeometry()
        position.setX(max(available.left(), min(position.x(), available.right() - self.popup.width() + 1)))
        position.setY(max(available.top(), min(position.y(), available.bottom() - self.popup.height() + 1)))
        self.popup.move(position)
        self.popup.show()
        self.search.setFocus()
        self.outside_ticks = 0
        self.dismiss_timer.start()

    def check_pointer(self):
        if not self.popup.isVisible():
            self.dismiss_timer.stop()
            return
        position = QCursor.pos()
        inside = (self.rect().contains(self.mapFromGlobal(position)) or
                  self.popup.rect().contains(self.popup.mapFromGlobal(position)))
        self.outside_ticks = 0 if inside else self.outside_ticks + 1
        if self.outside_ticks >= 3:
            self.popup.hide()
            self.dismiss_timer.stop()

    def choose_first(self):
        for row in range(self.choices.count()):
            item = self.choices.item(row)
            if not item.isHidden():
                self.choose_character(item)
                return

    def choose_character(self, item):
        name = item.text()
        self.popup.hide()
        self.dismiss_timer.stop()
        self.characterChosen.emit(name)


class YearModel(QAbstractListModel):
    """Grow the year list as the user scrolls in either direction."""

    def __init__(self, year, parent=None):
        super().__init__(parent)
        self.center_on(year)

    def center_on(self, year):
        self.beginResetModel()
        self.first_year = year - 100
        self.last_year = year + 100
        self.endResetModel()

    def extend(self, before=False):
        row = 0 if before else self.rowCount()
        self.beginInsertRows(QModelIndex(), row, row + 99)
        if before:
            self.first_year -= 100
        else:
            self.last_year += 100
        self.endInsertRows()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self.last_year - self.first_year + 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid():
            if role == Qt.ItemDataRole.DisplayRole:
                return str(self.first_year + index.row())
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return Qt.AlignmentFlag.AlignCenter
            if role == Qt.ItemDataRole.SizeHintRole:
                return QSize(130, 32)


class YearButton(QPushButton):
    yearChanged = Signal(int)

    def __init__(self, year: int, parent=None):
        super().__init__(parent)
        self.year = year
        self.setObjectName('sidebarAction')
        self.setAccessibleName('Choose current year')
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        source = (Path(__file__).parent / 'icons' / 'calendar.svg').read_text()
        pixmap = QPixmap()
        pixmap.loadFromData(source.replace('currentColor', '#e0e9df').encode(), 'SVG')
        self.setIcon(QIcon(pixmap))
        self.setIconSize(QSize(20, 20))
        self.setFixedSize(40, 40)
        self.popup = QFrame(self, Qt.WindowType.Popup)
        self.popup.setObjectName('yearPopup')
        self.popup.setAccessibleName('Current year selector')
        layout = QVBoxLayout(self.popup)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.addWidget(label('Current year', 'sectionTitle'))
        self.years = QListView()
        self.years.setAccessibleName('Current year')
        self.years.setUniformItemSizes(True)
        self.years.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.years.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.model = YearModel(year, self)
        self.years.setModel(self.model)
        self.extending = False
        self.years.verticalScrollBar().valueChanged.connect(self.extend_years)
        self.years.setFixedSize(160, 224)
        self.years.clicked.connect(self.choose_year)
        self.years.activated.connect(self.choose_year)
        layout.addWidget(self.years)
        self.dismiss_timer = QTimer(self)
        self.dismiss_timer.setInterval(100)
        self.dismiss_timer.timeout.connect(self.check_pointer)
        self.outside_ticks = 0
        self.clicked.connect(self.show_years)
        self.update_description()

    def update_description(self):
        self.setToolTip(f'Current year: {self.year} — scroll to choose a year')
        self.setAccessibleDescription(f'Current year: {self.year}')

    def enterEvent(self, event):
        super().enterEvent(event)
        self.show_years()

    def show_years(self):
        if self.popup.isVisible():
            return
        self.popup.adjustSize()
        position = self.mapToGlobal(QPoint(0, -self.popup.height()))
        available = self.screen().availableGeometry()
        position.setX(max(available.left(), min(position.x(), available.right() - self.popup.width() + 1)))
        if position.y() < available.top():
            position.setY(self.mapToGlobal(QPoint(0, self.height())).y())
        self.popup.move(position)
        index = self.model.index(self.year - self.model.first_year)
        self.years.setCurrentIndex(index)
        self.popup.show()
        self.years.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
        self.years.setFocus()
        self.outside_ticks = 0
        self.dismiss_timer.start()

    def extend_years(self, value):
        if self.extending or not self.popup.isVisible():
            return
        bar = self.years.verticalScrollBar()
        before = value < 96
        if before or value > bar.maximum() - 96:
            self.extending = True
            self.model.extend(before)
            self.years.doItemsLayout()
            if before:
                bar.setValue(value + 100 * 32)
            self.extending = False

    def check_pointer(self):
        if not self.popup.isVisible():
            self.dismiss_timer.stop()
            return
        position = QCursor.pos()
        inside = (self.rect().contains(self.mapFromGlobal(position)) or
                  self.popup.rect().contains(self.popup.mapFromGlobal(position)))
        self.outside_ticks = 0 if inside else self.outside_ticks + 1
        if self.outside_ticks >= 3:
            self.popup.hide()
            self.dismiss_timer.stop()

    def choose_year(self, index):
        self.year = self.model.first_year + index.row()
        self.update_description()
        self.yearChanged.emit(self.year)
        self.popup.hide()
        self.dismiss_timer.stop()


def label(text: str, name: str = '') -> QLabel:
    widget = QLabel(text)
    widget.setObjectName(name)
    return widget


def button(text: str, callback, tooltip: str = '') -> QPushButton:
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.clicked.connect(callback)
    widget.setToolTip(tooltip)
    return widget


def icon_button(icon: str, name: str, callback, tooltip: str) -> QPushButton:
    widget = button('', callback, tooltip)
    widget.setObjectName('sidebarAction')
    widget.setAccessibleName(name)
    widget.setIcon(QIcon(str(Path(__file__).parent / 'icons' / f'{icon}.svg')))
    widget.setIconSize(QSize(20, 20))
    widget.setFixedSize(40, 40)
    return widget


def thumbnail(path: Path) -> QIcon:
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid():
        reader.setScaledSize(size.scaled(80, 80, Qt.AspectRatioMode.KeepAspectRatioByExpanding))
    image = reader.read()
    canvas = QPixmap(72, 72)
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(0, 0, 72, 72, 16, 16)
    painter.setClipPath(clip)
    painter.fillRect(canvas.rect(), QColor('#465b45'))
    if not image.isNull():
        pixmap = QPixmap.fromImage(image).scaled(72, 72, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                               Qt.TransformationMode.SmoothTransformation)
        painter.drawPixmap((72 - pixmap.width()) // 2, (72 - pixmap.height()) // 2, pixmap)
    painter.end()
    return QIcon(canvas)


class TitleBar(QFrame):
    """Let the compositor move the frameless window from its top bar."""

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle:
                handle.startSystemMove()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().toggle_maximized()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class Portrait(QFrame):
    addRequested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName('portrait')
        self.setMinimumSize(160, 150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.pixmap = QPixmap()
        self.message = 'Select a character to see their portrait'
        self.paths = []
        self.path = None
        self.setMouseTracking(True)
        self.add_button = QPushButton('+', self)
        self.next_button = QPushButton(self)
        chevron = QPixmap()
        chevron.loadFromData(b'<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>', 'SVG')
        self.next_button.setIcon(QIcon(chevron))
        self.next_button.setIconSize(QSize(24, 24))
        for control, description in ((self.add_button, 'Add alternate picture'),
                                     (self.next_button, 'Next picture')):
            control.setFixedSize(32, 32)
            control.setAccessibleName(description)
            control.setToolTip(description)
            control.setCursor(Qt.CursorShape.PointingHandCursor)
            control.setStyleSheet('QPushButton { background: rgba(0, 0, 0, 160); color: white; '
                                 'border: none; border-radius: 16px; font-size: 24px; }'
                                 'QPushButton:hover { background: rgba(0, 0, 0, 210); }')
            control.hide()
        self.add_button.clicked.connect(self.addRequested.emit)
        self.next_button.clicked.connect(self.next_picture)

    def set_pictures(self, paths):
        self.paths = paths
        path = self.path if self.path in paths else next(iter(paths), None)
        self.load(path)
        self.update_controls()

    def next_picture(self):
        if self.paths:
            self.load(self.paths[(self.paths.index(self.path) + 1) % len(self.paths)])

    def update_controls(self):
        hovered = self.underMouse() and bool(self.paths)
        corner = self.add_button.geometry().adjusted(-12, -12, 12, 12)
        self.add_button.setVisible(hovered and corner.contains(self.mapFromGlobal(QCursor.pos())))
        self.next_button.setVisible(hovered and len(self.paths) > 1)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update_controls()

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        self.update_controls()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.add_button.hide()
        self.next_button.hide()

    def load(self, path: Path | None):
        self.path = path
        self.pixmap = QPixmap()
        if path:
            reader = QImageReader(str(path))
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid() and max(size.width(), size.height()) > 2200:
                reader.setScaledSize(size.scaled(2200, 2200, Qt.AspectRatioMode.KeepAspectRatio))
            self.pixmap = QPixmap.fromImage(reader.read())
            self.message = 'This image could not be opened.\n' + reader.errorString()
        else:
            self.message = 'Select a character to see their portrait'
        self.update_height()
        self.update()

    def update_height(self):
        height = 150
        if not self.pixmap.isNull():
            height = round(max(1, self.width() - 2) * self.pixmap.height() / self.pixmap.width()) + 2
        self.setFixedHeight(height)
        self.add_button.move(self.width() - 40, 8)
        self.next_button.move(self.width() - 40, self.height() - 40)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_height()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        available = self.rect().adjusted(1, 1, -1, -1)
        if available.isEmpty():
            return
        if self.pixmap.isNull():
            painter.setPen(self.palette().color(QPalette.ColorRole.PlaceholderText))
            painter.drawText(available, Qt.AlignmentFlag.AlignCenter,
                             self.message)
            return
        fitted = self.pixmap.scaled(available.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
        x = available.x() + (available.width() - fitted.width()) // 2
        y = available.y() + (available.height() - fitted.height()) // 2
        clip = QPainterPath()
        clip.addRoundedRect(x, y, fitted.width(), fitted.height(), 7, 7)
        painter.setClipPath(clip)
        painter.drawPixmap(x, y, fitted)


class SettingsDialog(QDialog):
    def __init__(self, folder: Path | None, parent, theme: str = 'light'):
        super().__init__(parent)
        self.setWindowTitle('Settings')
        self.setMinimumWidth(580)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 25, 28, 25)
        layout.setSpacing(18)
        layout.addWidget(label('Your creative workspace', 'sectionTitle'))
        description = label('Choose the project folder that holds your character group folders.\n'
                            'Each group contains the portraits for its character tree.')
        description.setWordWrap(True)
        layout.addWidget(description)
        layout.addWidget(label('PROJECT FOLDER', 'eyebrow'))
        row = QHBoxLayout()
        self.folder = QLineEdit(str(folder) if folder else '')
        self.folder.setPlaceholderText('Choose a project folder…')
        self.folder.setAccessibleName('Project folder')
        row.addWidget(self.folder, 1)
        row.addWidget(button('Browse…', self.browse))
        layout.addLayout(row)
        help_text = label('Notes are saved inside each group as Notes/Character name.md.\n'
                          'Existing notes are kept. Images stay in their original location.', 'muted')
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        theme_label = label('APPEARANCE', 'eyebrow')
        layout.addWidget(theme_label)
        self.theme = QComboBox()
        self.theme.setAccessibleName('Color theme')
        self.theme.addItem('Light', 'light')
        self.theme.addItem('Dark', 'dark')
        self.theme.setCurrentIndex(max(0, self.theme.findData(theme)))
        theme_label.setBuddy(self.theme)
        layout.addWidget(self.theme)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        actions.button(QDialogButtonBox.StandardButton.Ok).setText('Save settings')
        actions.button(QDialogButtonBox.StandardButton.Ok).setObjectName('primary')
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        layout.addWidget(actions)

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, 'Choose character project', self.folder.text())
        if folder:
            self.folder.setText(folder)


class NewCharacterDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('New character')
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(14)
        name_label = label('Character name', 'sectionTitle')
        self.name = QLineEdit()
        self.name.setAccessibleName('Character name')
        self.name.setPlaceholderText('Enter a name…')
        name_label.setBuddy(self.name)
        layout.addWidget(name_label)
        layout.addWidget(self.name)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        create = actions.button(QDialogButtonBox.StandardButton.Ok)
        create.setText('Create')
        create.setObjectName('primary')
        create.setEnabled(False)
        self.name.textChanged.connect(lambda value: create.setEnabled(bool(value.strip())))
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        layout.addWidget(actions)
        self.name.setFocus()


class RenameCharacterDialog(NewCharacterDialog):
    def __init__(self, parent, character: Character):
        super().__init__(parent)
        self.setWindowTitle('Edit character name')
        self.name.setText(character.name)
        self.name.selectAll()
        self.name.setFocus()
        self.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).setText('Save name')


class MainWindow(QMainWindow):
    def __init__(self, project: Path | None = None, settings: QSettings | None = None):
        super().__init__()
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.settings = settings if settings is not None else QSettings()
        self.set_theme(self.settings.value('theme', 'light'))
        self.project: Path | None = None
        self.groups: list[Path] = []
        self.group: Path | None = None
        self.characters: list[Character] = []
        self.current: Character | None = None
        self.original = b''
        self.note_metadata = ''
        self.dirty = False
        self.loading = False
        self.image_signature = ()
        self.setWindowTitle('Character Builder')
        self.resize(1220, 940)
        self.setMinimumSize(780, 650)
        self.watcher = QFileSystemWatcher(self)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.setInterval(350)
        self.refresh_timer.timeout.connect(self.refresh)
        self.watcher.directoryChanged.connect(self.group_directory_changed)
        self._build_ui()
        self._shortcuts()
        geometry = self.settings.value('geometry')
        if geometry:
            self.restoreGeometry(geometry)
        panel_state = self.settings.value('panel_state')
        if panel_state:
            self.outer_split.restoreState(panel_state)
        self.outer_split.splitterMoved.connect(self.save_panel_widths)
        saved = self.settings.value('project', '')
        # Upgrade the former default project to its containing group library.
        if not project and saved == str(EXAMPLE / 'Nursery'):
            self.settings.setValue('group', saved)
            saved = str(EXAMPLE)
        initial = project or (Path(saved) if saved else (EXAMPLE if EXAMPLE.is_dir() else None))
        if initial:
            self.open_project(initial)

    def _build_ui(self):
        shell = QWidget()
        row = QVBoxLayout(shell)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.setCentralWidget(shell)
        self.title_bar = TitleBar()
        self.title_bar.setObjectName('titleBar')
        self.title_bar.setFixedHeight(40)
        top = QHBoxLayout(self.title_bar)
        top.setContentsMargins(12, 4, 8, 4)
        top.setSpacing(4)
        top.addStretch()
        self.minimize_button = icon_button('minus', 'Minimize', self.showMinimized, 'Minimize')
        self.maximize_button = icon_button('maximize', 'Maximize', self.toggle_maximized, 'Maximize')
        self.close_button = icon_button('x', 'Close', self.close, 'Close')
        self.top_buttons = (self.minimize_button, self.maximize_button, self.close_button)
        for control in self.top_buttons:
            control.setObjectName('closeAction' if control is self.close_button else 'windowAction')
            control.setFixedSize(36, 32)
            control.setIconSize(QSize(18, 18))
            top.addWidget(control)
        row.addWidget(self.title_bar)
        self.outer_split = QSplitter(Qt.Orientation.Horizontal)
        self.outer_split.setChildrenCollapsible(False)
        row.addWidget(self.outer_split, 1)

        sidebar = QFrame()
        sidebar.setObjectName('sidebar')
        sidebar.setMinimumWidth(235)
        sidebar.setMaximumWidth(450)
        left = QVBoxLayout(sidebar)
        left.setContentsMargins(22, 29, 22, 24)
        left.setSpacing(17)
        self.group_combo = GroupComboBox()
        self.group_combo.setAccessibleName('Group')
        self.group_combo.setPlaceholderText('No groups available')
        self.group_combo.setEnabled(False)
        self.group_combo.currentIndexChanged.connect(self.select_group)
        left.addWidget(self.group_combo)
        self.search = QLineEdit()
        self.search.setPlaceholderText('Search characters…')
        self.search.setClearButtonEnabled(True)
        self.search.setAccessibleName('Search characters')
        self.search.textChanged.connect(self.filter_tree)
        left.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setRootIsDecorated(False)
        self.tree.setIndentation(10)
        self.tree.setIconSize(QSize(34, 34))
        self.tree.setAccessibleName('Character tree')
        self.tree.currentItemChanged.connect(self.select_item)
        self.tree.viewport().installEventFilter(self)
        self.tree.verticalScrollBar().valueChanged.connect(self.position_edit_button)
        self.edit_character_button = icon_button('pencil', 'Edit character name',
                                                 self.show_rename_character, 'Edit character name')
        self.edit_character_button.setParent(self.tree.viewport())
        self.edit_character_button.setObjectName('editCharacterName')
        self.edit_character_button.setFixedSize(28, 28)
        self.edit_character_button.setIconSize(QSize(18, 18))
        self.edit_character_button.hide()
        left.addWidget(self.tree, 1)
        self.no_matches = label('No matching characters.', 'muted')
        self.no_matches.hide()
        left.addWidget(self.no_matches)
        sidebar_actions = QHBoxLayout()
        sidebar_actions.setSpacing(8)
        self.refresh_button = icon_button('refresh-cw', 'Refresh workspace', self.refresh,
                                          'Refresh images and notes (F5)')
        self.settings_button = icon_button('settings', 'Settings', self.show_settings,
                                           'Choose your project folder and theme (Ctrl+,)')
        self.open_folder = icon_button('folder-open', 'Open folder', self.reveal_project,
                                       'Open folder in your file manager')
        self.open_folder.setEnabled(False)
        self.new_character_button = icon_button('plus', 'New character', self.show_new_character,
                                                'Create a character in the open group')
        self.new_character_button.setEnabled(False)
        year = self.settings.value('current_year', date.today().year, type=int)
        self.year_button = YearButton(year, self)
        self.year_button.yearChanged.connect(self.set_current_year)
        for action in (self.refresh_button, self.settings_button, self.open_folder, self.year_button):
            sidebar_actions.addWidget(action)
        sidebar_actions.addStretch()
        sidebar_actions.addWidget(self.new_character_button)
        left.addLayout(sidebar_actions)
        self.outer_split.addWidget(sidebar)

        content = QWidget()
        main = QVBoxLayout(content)
        main.setContentsMargins(0, 26, 0, 12)
        main.setSpacing(15)

        heading = QWidget()
        heading_layout = QVBoxLayout(heading)
        heading_layout.setContentsMargins(34, 0, 34, 0)
        heading_layout.setSpacing(15)
        self.subtitle = label('Choose a project in Settings to begin.', 'muted')
        heading_layout.addWidget(self.subtitle)
        self.title = label('Every character has a story.', 'title')
        self.title.setWordWrap(True)
        heading_layout.addWidget(self.title)
        main.addWidget(heading)

        notes_card = QFrame()
        self.notes_card = notes_card
        notes_card.setObjectName('card')
        notes_card.setMinimumHeight(215)
        notes = QVBoxLayout(notes_card)
        notes.setContentsMargins(22, 15, 22, 13)
        notes.setSpacing(8)
        self.editor = NoteEditor()
        self.note_font_size = max(6, min(96, self.settings.value('note_font_size', 15, type=int)))
        self.editor.setStyleSheet(f'QTextEdit {{ font-size: {self.note_font_size}px; }}')
        self.editor.fontSizeChangeRequested.connect(self.change_note_font_size)
        self.editor.set_paragraph_spacing(14)
        self.highlighter = MarkdownHighlighter(self.editor.document(), markdown_theme(self.theme), self.editor)
        self.editor.setPlaceholderText('Who are they? Start their story here…\n\nUse Markdown for headings, lists, and more.')
        self.editor.setTabStopDistance(32)
        self.editor.sourceChanged.connect(self.text_changed)
        self.editor.setAccessibleName('Character notes Markdown editor')
        notes.addWidget(self.editor, 1)
        footer = QHBoxLayout()
        self.word_count = label('0 words', 'muted')
        self.save_status = label('Ready', 'muted')
        footer.addStretch()
        footer.addWidget(self.word_count)
        footer.addSpacing(16)
        footer.addWidget(self.save_status)
        notes.addLayout(footer)
        main.addWidget(notes_card, 1)
        self.outer_split.addWidget(content)
        self.outer_split.setStretchFactor(1, 1)
        self.right_panel = QScrollArea()
        self.right_panel.setObjectName('rightPanel')
        self.right_panel.setAccessibleName('Right panel')
        self.right_panel.setMinimumWidth(180)
        self.right_panel.setMaximumWidth(450)
        self.right_panel.setWidgetResizable(True)
        self.right_panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.right_panel.setFrameShape(QFrame.Shape.NoFrame)
        panel_content = QWidget()
        panel_content.setObjectName('rightPanelContent')
        self.right_panel.setWidget(panel_content)
        panel_layout = QVBoxLayout(panel_content)
        panel_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        panel_layout.setContentsMargins(20, 26, 20, 20)
        self.portrait = Portrait()
        self.portrait.addRequested.connect(self.add_alt_picture)
        panel_layout.addWidget(self.portrait)
        panel_layout.addSpacing(15)
        birth_year_label = label('Birth Year', 'sectionTitle')
        self.birth_year = QLineEdit()
        self.birth_year.setAccessibleName('Birth Year')
        birth_year_label.setBuddy(self.birth_year)
        self.birth_year.textChanged.connect(self.text_changed)
        panel_layout.addWidget(birth_year_label)
        panel_layout.addWidget(self.birth_year)
        linked_box = QFrame()
        linked_box.setObjectName('linkedBox')
        linked_layout = QVBoxLayout(linked_box)
        linked_layout.setContentsMargins(10, 8, 10, 10)
        linked_header = QHBoxLayout()
        linked_header.addWidget(label('Linked', 'sectionTitle'))
        linked_header.addStretch()
        self.link_picker = LinkPickerButton()
        self.link_picker.characterChosen.connect(lambda name: self.change_link(name, True))
        linked_header.addWidget(self.link_picker)
        linked_layout.addLayout(linked_header)
        self.linked_list = QListWidget()
        self.linked_list.setAccessibleName('Linked characters')
        self.linked_list.setMaximumHeight(220)
        self.linked_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.linked_list.customContextMenuRequested.connect(self.show_link_menu)
        self.linked_list.itemDoubleClicked.connect(self.open_linked_character)
        linked_layout.addWidget(self.linked_list)
        panel_layout.addSpacing(20)
        panel_layout.addWidget(linked_box)
        self.family_controls = {}
        for field, title in (('parents', 'Parent'), ('children', 'Child')):
            box = QFrame()
            box.setObjectName(f'{field}Box')
            layout = QVBoxLayout(box)
            layout.setContentsMargins(10, 8, 10, 10)
            header = QHBoxLayout()
            header.addWidget(label(title, 'sectionTitle'))
            header.addStretch()
            if field == 'children':
                self.show_parent_button = QPushButton()
                self.show_parent_button.setObjectName('showParentButton')
                self.show_parent_button.setFixedSize(28, 28)
                self.show_parent_button.setIconSize(QSize(24, 24))
                self.show_parent_button.setAccessibleName('Add Parent list')
                self.show_parent_button.setToolTip('Add Parent list')
                self.show_parent_button.setCursor(Qt.CursorShape.PointingHandCursor)
                self.show_parent_button.clicked.connect(self.show_parent_box)
                header.addWidget(self.show_parent_button)
            picker = LinkPickerButton(relation=title.lower())
            picker.characterChosen.connect(
                lambda name, key=field: self.change_family(name, True, key))
            header.addWidget(picker)
            layout.addLayout(header)
            names = QListWidget()
            names.setAccessibleName(f'{title} characters')
            names.setMaximumHeight(220)
            names.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            names.customContextMenuRequested.connect(
                lambda position, key=field: self.show_family_menu(position, key))
            names.itemDoubleClicked.connect(self.open_linked_character)
            layout.addWidget(names)
            panel_layout.addWidget(box)
            self.family_controls[field] = (box, picker, names)
        self.parent_box, self.parent_picker, self.parent_list = self.family_controls['parents']
        self.child_box, self.child_picker, self.child_list = self.family_controls['children']
        self.parent_box.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.parent_box.customContextMenuRequested.connect(self.show_parent_box_menu)
        self.parent_box.hide()
        self.last_name = QLineEdit()
        self.aka = QLineEdit()
        self.narrator_voice_prompt = QPlainTextEdit()
        self.narrator_voice_prompt.setFixedHeight(90)
        self.narrator_voice_prompt.setTabChangesFocus(True)
        self.metadata_fields = {
            'last_name': self.last_name,
            'aka': self.aka,
            'narrator_voice_prompt': self.narrator_voice_prompt,
        }
        for title, field in zip(('Last Name', 'AKA', 'Narrator Voice Prompt'),
                                self.metadata_fields.values()):
            field_label = label(title, 'sectionTitle')
            field_label.setBuddy(field)
            field.setAccessibleName(title)
            field.textChanged.connect(self.text_changed)
            panel_layout.addWidget(field_label)
            panel_layout.addWidget(field)
        self.outer_split.addWidget(self.right_panel)
        self.outer_split.setSizes([285, 675, 260])
        self._enable_notes(False)
        self.update_top_controls()

    def toggle_maximized(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, 'top_buttons'):
            self.update_top_controls()

    def update_top_controls(self):
        maximize_action = 'Restore' if self.isMaximized() else 'Maximize'
        self.maximize_button.setAccessibleName(maximize_action)
        self.maximize_button.setToolTip(maximize_action)
        names = ('minus',
                 'restore' if self.isMaximized() else 'maximize', 'x')
        color = '#e3ebe2' if self.theme == 'dark' else '#39453b'
        for control, name in zip(self.top_buttons, names):
            source = (Path(__file__).parent / 'icons' / f'{name}.svg').read_text()
            pixmap = QPixmap()
            pixmap.loadFromData(source.replace('currentColor', color).encode(), 'SVG')
            control.setIcon(QIcon(pixmap))
        source = (Path(__file__).parent / 'icons' / 'user-round-group.svg').read_text()
        pixmap = QPixmap()
        pixmap.loadFromData(source.replace('currentColor', color).encode(), 'SVG')
        self.show_parent_button.setIcon(QIcon(pixmap))

    def _shortcuts(self):
        for sequence, action in [('Ctrl+S', lambda: self.save_current()),
                                 ('Ctrl+,', self.show_settings), ('F5', self.refresh),
                                 ('Ctrl+F', self.search.setFocus)]:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(action)

    def change_note_font_size(self, delta: int):
        self.note_font_size = max(6, min(96, self.note_font_size + delta))
        self.editor.setStyleSheet(f'QTextEdit {{ font-size: {self.note_font_size}px; }}')
        self.editor.setTabStopDistance(self.editor.fontMetrics().horizontalAdvance(' ') * 4)
        self.highlighter.rehighlight()
        self.editor.schedule_code_panel_update(full=True)
        self.settings.setValue('note_font_size', self.note_font_size)
        self.settings.sync()

    def _enable_notes(self, enabled: bool):
        self.editor.setEnabled(enabled)
        self.birth_year.setEnabled(enabled)
        for field in self.metadata_fields.values():
            field.setEnabled(enabled)
        self.link_picker.setEnabled(enabled and self.link_picker.choices.count() > 0)
        self.linked_list.setEnabled(enabled)
        for box, picker, names in self.family_controls.values():
            picker.setEnabled(enabled and picker.choices.count() > 0)
            names.setEnabled(enabled)
        self.show_parent_button.setEnabled(enabled)

    def open_project(self, folder: Path) -> bool:
        if not self.save_current():
            return False
        try:
            folder = folder.expanduser().resolve()
            groups = discover_groups(folder)
            for candidate in groups:
                ensure_alt_pictures(candidate)
                ensure_group_template(candidate)
            preferred = self.group if folder == self.project else Path(self.settings.value('group', ''))
            group = preferred if preferred in groups else next(iter(groups), None)
            characters = discover(group) if group else []
        except (OSError, ProjectError) as error:
            QMessageBox.warning(self, 'Cannot open project', str(error))
            return False
        self.project = folder
        self.groups = groups
        self.settings.setValue('project', str(folder))
        self.open_folder.setEnabled(True)
        self.load_group(group, characters)
        return True

    def update_group_choices(self):
        self.group_combo.blockSignals(True)
        self.group_combo.clear()
        for group in self.groups:
            self.group_combo.addItem(group.name, group)
        self.group_combo.setCurrentIndex(self.groups.index(self.group) if self.group in self.groups else -1)
        self.group_combo.setEnabled(bool(self.groups))
        self.group_combo.setToolTip(str(self.group) if self.group else 'Create a group folder inside your project.')
        self.group_combo.blockSignals(False)

    def select_group(self, index: int):
        group = self.group_combo.itemData(index)
        if not group or group == self.group:
            return
        if not self.save_current():
            self.update_group_choices()
            return
        try:
            characters = discover(group)
        except (OSError, ProjectError) as error:
            QMessageBox.warning(self, 'Cannot open group', str(error))
            self.update_group_choices()
            return
        self.load_group(group, characters)

    def load_group(self, group: Path | None, characters: list[Character]):
        self.group = group
        self.new_character_button.setEnabled(group is not None)
        self.characters = characters
        self.image_signature = self._image_signature(characters)
        self.clear_character()
        self.search.clear()
        self.settings.setValue('group', str(group) if group else '')
        self.update_group_choices()
        folder = group or self.project
        self.setWindowTitle(f'{folder.name} — Character Builder')
        self.populate_tree()
        self.watch_project()

    def group_directory_changed(self, path: str):
        folder = Path(path)
        if folder in self.groups and folder != self.group:
            try:
                discover(folder)
            except (OSError, ProjectError) as error:
                self.save_status.setText('Group unavailable')
                self.save_status.setToolTip(str(error))
        self.refresh_timer.start()

    def watch_project(self):
        paths = self.watcher.directories()
        if paths:
            self.watcher.removePaths(paths)
        if self.project and self.project.is_dir():
            paths = [self.project, *self.groups]
            if self.group:
                paths.append(self.group / 'Notes')
                paths.append(self.group / 'Alt Pictures')
            self.watcher.addPaths([str(path) for path in paths if path.is_dir()])

    def populate_tree(self):
        selected = self.current.image if self.current else None
        self.tree.blockSignals(True)
        self.tree.clear()
        selected_item = None
        for character in linked_character_order(self.characters):
            item = QTreeWidgetItem([character.name])
            item.setIcon(0, thumbnail(character.image))
            item.setData(0, Qt.ItemDataRole.UserRole, character)
            item.setToolTip(0, character.image.name)
            self.tree.addTopLevelItem(item)
            if character.image == selected:
                selected_item = item
        self.tree.blockSignals(False)
        self.reorder_linked_tree()
        self.update_age()
        self.filter_tree(self.search.text())
        target = selected_item or (self.tree.topLevelItem(0) if self.characters else None)
        if target:
            self.tree.setCurrentItem(target)
        else:
            self.clear_character()
            self.title.setText('A new story starts here.')
            self.subtitle.setText('Add portrait images to this group folder to see your characters.' if self.group
                                  else 'Add character group folders inside your project folder to begin.')

    def refresh(self):
        if not self.project or not self.save_current(interactive=False):
            return
        try:
            groups = discover_groups(self.project)
            for candidate in groups:
                ensure_alt_pictures(candidate)
                ensure_group_template(candidate)
            group = self.group if self.group in groups else next(iter(groups), None)
            characters = discover(group) if group else []
        except (OSError, ProjectError) as error:
            self.save_status.setText('Project unavailable')
            self.save_status.setToolTip(str(error))
            return
        self.groups = groups
        if group != self.group:
            self.load_group(group, characters)
            return
        self.update_group_choices()
        signature = self._image_signature(characters)
        if signature != self.image_signature:
            self.characters = characters
            self.image_signature = signature
            self.populate_tree()
        elif self.current:
            try:
                changed = self.current.note.read_bytes() != self.original
            except OSError:
                changed = True
            if changed:
                self.select_item(self.tree.currentItem(), self.tree.currentItem())
        self.watch_project()

        self.reorder_linked_tree()
        self.update_age()
        self.update_link_controls()
        self.refresh_portrait()

    def refresh_portrait(self):
        try:
            paths = [self.current.image, *alternate_pictures(self.current)] if self.current else []
        except OSError as error:
            self.save_status.setText('Alternate pictures unavailable')
            self.save_status.setToolTip(str(error))
            return
        self.portrait.set_pictures(paths)

    def add_alt_picture(self):
        if not self.current:
            return
        character = self.current
        filename, _ = QFileDialog.getOpenFileName(
            self, f'Add alternate picture for {character.name}', str(character.image.parent),
            'Images (' + ' '.join('*' + extension for extension in sorted(image_extensions())) + ')')
        if not filename:
            return
        try:
            destination = add_alternate_picture(character, Path(filename))
        except (OSError, ProjectError) as error:
            QMessageBox.warning(self, 'Could not add alternate picture', str(error))
            return
        if self.current == character:
            self.refresh_portrait()
            self.portrait.load(destination)

    def reorder_linked_tree(self):
        """Move existing rows so selection and the editor's undo history survive."""
        selected = self.tree.currentItem()
        self.tree.blockSignals(True)
        items = {item.data(0, Qt.ItemDataRole.UserRole).name: item for item in self.tree_items()}
        for item in items.values():
            item.takeChildren()
        while self.tree.topLevelItemCount():
            self.tree.takeTopLevelItem(0)
        ordered = linked_character_order(self.characters)
        children = {name: set() for name in items}
        for character in ordered:
            try:
                metadata, _ = split_note_metadata(read_note(character.note)[0])
            except (OSError, UnicodeError):
                continue
            for field in ('children', 'parents'):
                try:
                    names = read_relationship(metadata, field)
                except ProjectError:
                    continue
                for name in names:
                    if name in items and name != character.name:
                        parent, child = (character.name, name) if field == 'children' else (name, character.name)
                        children[parent].add(child)
        # Co-parents share a level and precede all of their shared children.
        # Use groups to keep a character's row unique, including blended families.
        groups = {name: name for name in items}

        def group(name):
            while groups[name] != name:
                name = groups[name]
            return name

        child_parents = {name: [] for name in items}
        for character in ordered:
            for child in children[character.name]:
                child_parents[child].append(character.name)
        for names in child_parents.values():
            for name in names[1:]:
                groups[group(name)] = group(names[0])
        members = {}
        for character in ordered:
            members.setdefault(group(character.name), []).append(character.name)
        parents = {}
        for child, names in child_parents.items():
            child_group = group(child)
            for name in names:
                parent_group = group(name)
                ancestor = parent_group
                while ancestor in parents and ancestor != child_group:
                    ancestor = parents[ancestor]
                # Ignore cyclic imported relationships without dropping rows.
                if child_group not in parents and ancestor != child_group:
                    parents[child_group] = parent_group
        self.tree_families = {name: names for names in members.values() for name in names}
        for family, names in members.items():
            container = items[members[parents[family]][-1]] if family in parents else None
            for name in names:
                if container is None:
                    self.tree.addTopLevelItem(items[name])
                else:
                    container.addChild(items[name])
        self.tree.expandAll()
        self.tree.setCurrentItem(selected)
        self.tree.blockSignals(False)
        self.filter_tree(self.search.text())
        self.position_edit_button()

    def tree_items(self):
        """Walk every character row, including nested descendants."""
        pending = [self.tree.topLevelItem(i) for i in reversed(range(self.tree.topLevelItemCount()))]
        while pending:
            item = pending.pop()
            yield item
            pending.extend(item.child(i) for i in reversed(range(item.childCount())))

    def update_link_controls(self):
        self.linked_list.clear()
        candidates = []
        names = []
        error_text = ''
        if self.current:
            try:
                names = read_linked(self.note_metadata)
            except ProjectError as error:
                error_text = str(error)
            self.linked_list.addItems(names)
            for character in self.characters:
                if character != self.current and character.name not in names:
                    candidates.append(character.name)
        self.link_picker.set_characters(candidates)
        self.link_picker.setEnabled(bool(self.current and candidates and not error_text))
        self.linked_list.setToolTip(error_text or 'Double-click to open; right-click to remove a link.')
        self.update_family_controls()

    def update_family_controls(self):
        for field, (box, picker, names_list) in self.family_controls.items():
            names_list.clear()
            names, error_text = [], ''
            if self.current:
                try:
                    names = read_relationship(self.note_metadata, field)
                except ProjectError as error:
                    error_text = str(error)
            names_list.addItems(names)
            candidates = [person.name for person in self.characters
                          if self.current and person != self.current and person.name not in names]
            picker.set_characters(candidates)
            picker.setEnabled(bool(self.current and candidates and not error_text))
            names_list.setToolTip(error_text or 'Double-click to open; right-click to remove.')
            if field == 'parents':
                preference = read_metadata_text(self.note_metadata, 'show_parents')
                visible = bool(self.current and preference != 'false' and
                               (names or error_text or preference == 'true'))
                box.setVisible(visible)
                self.show_parent_button.setVisible(not visible)
        self.show_parent_button.setEnabled(bool(self.current))

    def show_parent_box_menu(self, position):
        if not self.current:
            return
        menu = QMenu(self.parent_box)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction('Remove Parent list', lambda: self.set_parent_box_visible(False))
        menu.popup(self.parent_box.mapToGlobal(position))

    def show_parent_box(self):
        self.set_parent_box_visible(True)

    def set_parent_box_visible(self, visible: bool):
        if not self.current or not self.save_current():
            return
        metadata = write_metadata_text(self.note_metadata, 'show_parents', 'true' if visible else 'false')
        try:
            original = save_note(self.current.note, metadata + self.editor.toPlainText(), self.original)
        except (OSError, ProjectError) as error:
            QMessageBox.warning(self, 'Could not update Parent list', str(error))
            return
        self.note_metadata, self.original = metadata, original
        self.update_family_controls()

    def show_family_menu(self, position, field):
        names = self.family_controls[field][2]
        item = names.itemAt(position)
        if not self.current or (item is None and field != 'parents'):
            return
        menu = QMenu(names)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if item is not None:
            names.setCurrentItem(item)
            name = item.text()
            menu.addAction('Remove', lambda: self.change_family(name, False, field))
        if field == 'parents':
            if item is not None:
                menu.addSeparator()
            menu.addAction('Remove Parent list', lambda: self.set_parent_box_visible(False))
        menu.popup(names.viewport().mapToGlobal(position))

    def change_family(self, name: str, added: bool, field: str):
        if not self.current:
            return
        other = next((person for person in self.characters if person.name == name), None)
        if not other or other == self.current or not self.save_current():
            return
        try:
            metadata, original = set_character_relationship(
                self.current, other, added, self.original, field)
        except (OSError, UnicodeError, ProjectError) as error:
            QMessageBox.warning(self, 'Could not update family characters', str(error))
            return
        self.note_metadata, self.original = metadata, original
        self.save_status.setText('✓ All changes saved')
        self.save_status.setToolTip('')
        self.update_family_controls()
        self.update_link_controls()
        self.reorder_linked_tree()

    def show_link_menu(self, position):
        item = self.linked_list.itemAt(position)
        if item is None:
            return
        self.linked_list.setCurrentItem(item)
        name = item.text()
        menu = QMenu(self.linked_list)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction('Remove', lambda: self.change_link(name, False))
        menu.popup(self.linked_list.viewport().mapToGlobal(position))

    def change_link(self, name: str, linked: bool):
        if not self.current:
            return
        other = next((character for character in self.characters if character.name == name), None)
        if not other or other == self.current:
            return
        if not self.save_current():
            return
        try:
            metadata, original = set_character_link(self.current, other, linked, self.original)
        except (OSError, UnicodeError, ProjectError) as error:
            QMessageBox.warning(self, 'Could not update linked characters', str(error))
            return
        self.note_metadata, self.original = metadata, original
        self.save_status.setText('✓ All changes saved')
        self.save_status.setToolTip('')
        self.update_link_controls()
        self.reorder_linked_tree()

    def open_linked_character(self, linked_item):
        for item in self.tree_items():
            if item.data(0, Qt.ItemDataRole.UserRole).name == linked_item.text():
                self.search.clear()
                ancestor = item.parent()
                while ancestor:
                    ancestor.setExpanded(True)
                    ancestor = ancestor.parent()
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)
                return

    @staticmethod
    def _image_signature(characters):
        result = []
        for character in characters:
            try:
                stat = character.image.stat()
                result.append((character.image, stat.st_mtime_ns, stat.st_size))
            except OSError:
                result.append((character.image, None, None))
        return tuple(result)

    def filter_tree(self, text: str):
        items = {item.data(0, Qt.ItemDataRole.UserRole).name: item for item in self.tree_items()}
        matches = {name for name in items if text.casefold() in name.casefold()}
        visible = set()
        pending = list(matches)
        families = getattr(self, 'tree_families', {})
        while pending:
            name = pending.pop()
            if name in visible:
                continue
            visible.add(name)
            pending.extend(member for member in families.get(name, []) if member not in visible)
            parent = items[name].parent()
            if parent:
                pending.append(parent.data(0, Qt.ItemDataRole.UserRole).name)
        for name, item in items.items():
            item.setHidden(name not in visible)
            if text and name in visible:
                item.setExpanded(True)
        self.no_matches.setVisible(bool(text) and not matches)
        self.position_edit_button()

    def eventFilter(self, watched, event):
        if watched is self.tree.viewport() and event.type() == QEvent.Type.Resize:
            QTimer.singleShot(0, self.position_edit_button)
        return super().eventFilter(watched, event)

    def position_edit_button(self):
        item = self.tree.currentItem()
        if not item or item.isHidden() or not self.current:
            self.edit_character_button.hide()
            return
        row = self.tree.visualItemRect(item)
        viewport = self.tree.viewport().rect()
        if row.isEmpty() or not row.intersects(viewport):
            self.edit_character_button.hide()
            return
        button = self.edit_character_button
        button.move(min(row.right(), viewport.right()) - button.width() - 7,
                    row.center().y() - button.height() // 2)
        button.show()
        button.raise_()

    def select_item(self, item, previous):
        if not item:
            return
        if not self.save_current():
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(previous)
            self.tree.blockSignals(False)
            return
        character = item.data(0, Qt.ItemDataRole.UserRole)
        try:
            text, original = read_note(character.note)
        except (OSError, UnicodeError) as error:
            QMessageBox.warning(self, 'Cannot read note', str(error))
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(previous)
            self.tree.blockSignals(False)
            return
        changed_character = self.current != character
        self.current = character
        self.original = original
        self.loading = True
        self.note_metadata, text = split_note_metadata(text)
        self.birth_year.setText(read_birth_year(self.note_metadata))
        for key, field in self.metadata_fields.items():
            value = read_metadata_text(self.note_metadata, key)
            if isinstance(field, QPlainTextEdit):
                field.setPlainText(value)
            else:
                field.setText(value)
        self.editor.setPlainText(text)
        self.loading = False
        self.dirty = False
        self.title.setText(character.name)
        self.update_age(current_only=True)
        self.subtitle.hide()
        self.save_status.setText('✓ All changes saved')
        self.save_status.setToolTip('')
        if changed_character:
            self.portrait.path = None
        self.refresh_portrait()
        self._enable_notes(True)
        self.update_link_controls()
        self.setWindowTitle(f'{character.name} — {self.group.name} — Character Builder')
        self.position_edit_button()

    def show_rename_character(self):
        if not self.current or not self.save_current():
            return
        dialog = RenameCharacterDialog(self, self.current)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                renamed = rename_character(self.current, dialog.name.text())
            except (OSError, UnicodeError, ProjectError) as error:
                QMessageBox.warning(dialog, 'Cannot rename character', str(error))
                continue
            self.current = renamed
            self.refresh()
            return

    def clear_character(self):
        self.current = None
        self.edit_character_button.hide()
        self.title.setText('Every character has a story.')
        self.subtitle.show()
        self.loading = True
        self.note_metadata = ''
        self.birth_year.clear()
        for field in self.metadata_fields.values():
            field.clear()
        self.editor.clear()
        self.loading = False
        self.dirty = False
        self.portrait.set_pictures([])
        self._enable_notes(False)
        self.update_link_controls()
        self.save_status.setText('Ready')

    def text_changed(self):
        self.update_age(current_only=True)
        words = len(self.editor.toPlainText().split())
        self.word_count.setText(f'{words} word' + ('' if words == 1 else 's'))
        if not self.loading and self.current:
            self.dirty = True
            self.save_status.setText('Saving…')
            self.save_current(interactive=False)

    def update_age(self, current_only: bool = False):
        if self.loading:
            return
        for item in self.tree_items():
            character = item.data(0, Qt.ItemDataRole.UserRole)
            if current_only and character != self.current:
                continue
            text = character.name
            try:
                if character == self.current:
                    year = self.birth_year.text()
                else:
                    metadata, _ = split_note_metadata(read_note(character.note)[0])
                    year = read_birth_year(metadata)
                birth_year = int(year.strip())
            except (OSError, UnicodeError, ValueError):
                pass
            else:
                text += f' — {self.year_button.year - birth_year}'
            item.setText(0, text)

    def save_current(self, interactive: bool = True) -> bool:
        if not self.dirty or not self.current:
            return True
        try:
            metadata = write_birth_year(self.note_metadata, self.birth_year.text())
            for key, field in self.metadata_fields.items():
                value = field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text()
                metadata = write_metadata_text(metadata, key, value)
            if metadata and not metadata.endswith('\n'):
                metadata += '\n'
            self.original = save_note(self.current.note, metadata + self.editor.toPlainText(), self.original)
        except (OSError, ProjectError) as error:
            self.save_status.setText('⚠ Not saved — Ctrl+S to retry')
            self.save_status.setToolTip(str(error))
            if interactive:
                QMessageBox.warning(self, 'Your notes could not be saved', str(error))
            return False
        self.note_metadata = metadata
        self.dirty = False
        self.save_status.setText('✓ All changes saved')
        self.save_status.setToolTip('')
        return True

    def show_settings(self):
        dialog = SettingsDialog(self.project, self, self.theme)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.set_theme(dialog.theme.currentData())
            if dialog.folder.text().strip():
                folder = Path(dialog.folder.text().strip()).expanduser().resolve()
                if folder != self.project:
                    self.open_project(folder)

    def show_new_character(self):
        if not self.group:
            return
        dialog = NewCharacterDialog(self)
        while dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                created = create_character(self.group, dialog.name.text())
            except (OSError, ProjectError) as error:
                QMessageBox.warning(dialog, 'Cannot create character', str(error))
                continue
            self.refresh()
            for item in self.tree_items():
                if item.data(0, Qt.ItemDataRole.UserRole).image == created:
                    self.tree.setCurrentItem(item)
                    break
            return

    def set_theme(self, theme: str):
        self.theme = theme if theme in ('light', 'dark') else 'light'
        app = QApplication.instance()
        app.setPalette(theme_palette(self.theme))
        app.setStyleSheet(theme_stylesheet(self.theme))
        if hasattr(self, 'highlighter'):
            self.highlighter.update_colors(markdown_theme(self.theme))
        if hasattr(self, 'top_buttons'):
            self.update_top_controls()
        self.settings.setValue('theme', self.theme)
        self.settings.sync()

    def reveal_project(self):
        if self.project:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.project)))

    def set_current_year(self, year: int):
        self.year_button.year = year
        self.year_button.update_description()
        self.settings.setValue('current_year', year)
        self.settings.sync()
        self.update_age()

    def save_panel_widths(self):
        self.settings.setValue('panel_state', self.outer_split.saveState())
        self.settings.sync()

    def closeEvent(self, event):
        if not self.save_current():
            event.ignore()
            return
        self.settings.setValue('geometry', self.saveGeometry())
        self.save_panel_widths()
        event.accept()


def main():
    parser = argparse.ArgumentParser(description='Character Builder — portraits and Markdown notes')
    parser.add_argument('project', nargs='?', type=Path, help='Project folder to open')
    args = parser.parse_args()
    app = QApplication(sys.argv[:1])
    app.setOrganizationName('CharacterBuilder')
    app.setApplicationName('Character Builder')
    app.setDesktopFileName('io.github.characterbuilder.CharacterBuilder')
    app.setStyle('Fusion')
    icon_path = Path(__file__).resolve().parent.parent / 'assets' / 'character-builder.svg'
    app.setWindowIcon(QIcon.fromTheme('io.github.characterbuilder.CharacterBuilder', QIcon(str(icon_path))))
    window = MainWindow(args.project)
    window.show()
    sys.exit(app.exec())


if __name__ == '__main__':
    main()

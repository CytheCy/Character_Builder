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
    QAbstractItemView, QCompleter, QLabel, QLineEdit, QListView, QListWidget, QMainWindow, QMessageBox, QPushButton,
    QSizePolicy, QSplitter, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from .project import (
    Character, ProjectError, discover, discover_groups, read_birth_year, read_note,
    linked_character_order, read_linked, save_note, set_character_link, split_note_metadata, write_birth_year,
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
    def __init__(self):
        super().__init__()
        self.setObjectName('portrait')
        self.setMinimumSize(160, 150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.pixmap = QPixmap()
        self.message = 'Select a character to see their portrait'
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        self.title = label('Every character has a story.', 'title')
        self.title.setWordWrap(True)
        self.title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.title)
        self.age = label('', 'muted')
        self.age.setAccessibleName('Character age')
        self.age.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        layout.addWidget(self.age)
        self.age.hide()
        layout.addStretch()

    def load(self, path: Path | None):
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
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        heading_bottom = (self.age.geometry().bottom() if not self.age.isHidden()
                          else self.title.geometry().bottom())
        available = self.rect().adjusted(16, heading_bottom + 12, -16, -12)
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
        self.watcher.directoryChanged.connect(lambda _: self.refresh_timer.start())
        self._build_ui()
        self._shortcuts()
        geometry = self.settings.value('geometry')
        if geometry:
            self.restoreGeometry(geometry)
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
        self.panel_button = icon_button('panel-right', 'Open right panel',
                                        self.toggle_right_panel, 'Open right panel')
        self.panel_button.setCheckable(True)
        self.minimize_button = icon_button('minus', 'Minimize', self.showMinimized, 'Minimize')
        self.maximize_button = icon_button('maximize', 'Maximize', self.toggle_maximized, 'Maximize')
        self.close_button = icon_button('x', 'Close', self.close, 'Close')
        self.top_buttons = (self.panel_button, self.minimize_button,
                            self.maximize_button, self.close_button)
        for control in self.top_buttons:
            control.setObjectName('closeAction' if control is self.close_button else 'windowAction')
            control.setFixedSize(36, 32)
            control.setIconSize(QSize(18, 18))
            top.addWidget(control)
        self.panel_button.setObjectName('panelAction')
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
        self.tree.setIndentation(0)
        self.tree.setIconSize(QSize(34, 34))
        self.tree.setAccessibleName('Character tree')
        self.tree.currentItemChanged.connect(self.select_item)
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
        year = self.settings.value('current_year', date.today().year, type=int)
        self.year_button = YearButton(year, self)
        self.year_button.yearChanged.connect(self.set_current_year)
        for action in (self.refresh_button, self.settings_button, self.open_folder, self.year_button):
            sidebar_actions.addWidget(action)
        sidebar_actions.addStretch()
        left.addLayout(sidebar_actions)
        self.outer_split.addWidget(sidebar)

        content = QWidget()
        main = QVBoxLayout(content)
        main.setContentsMargins(34, 26, 34, 12)
        main.setSpacing(15)

        self.subtitle = label('Choose a project in Settings to begin.', 'muted')
        main.addWidget(self.subtitle)
        self.detail_split = QSplitter(Qt.Orientation.Vertical)
        self.detail_split.setChildrenCollapsible(False)
        self.detail_split.setHandleWidth(13)
        self.portrait = Portrait()
        self.title = self.portrait.title
        self.detail_split.addWidget(self.portrait)

        notes_card = QFrame()
        self.notes_card = notes_card
        notes_card.setObjectName('card')
        notes_card.setMinimumHeight(215)
        notes = QVBoxLayout(notes_card)
        notes.setContentsMargins(22, 15, 22, 13)
        notes.setSpacing(8)
        self.editor = NoteEditor()
        self.editor.set_paragraph_spacing(14)
        self.highlighter = MarkdownHighlighter(self.editor.document(), markdown_theme(self.theme), self.editor)
        self.editor.setPlaceholderText('Who are they? Start their story here…\n\nUse Markdown for headings, lists, and more.')
        self.editor.setTabStopDistance(32)
        self.editor.sourceChanged.connect(self.text_changed)
        self.editor.setAccessibleName('Character notes Markdown editor')
        notes.addWidget(self.editor, 1)
        footer = QHBoxLayout()
        self.note_filename = label('MARKDOWN · .md', 'muted')
        self.word_count = label('0 words', 'muted')
        self.save_status = label('Ready', 'muted')
        footer.addWidget(self.note_filename)
        footer.addStretch()
        footer.addWidget(self.word_count)
        footer.addSpacing(16)
        footer.addWidget(self.save_status)
        notes.addLayout(footer)
        self.detail_split.addWidget(notes_card)
        self.detail_split.setSizes([470, 270])
        main.addWidget(self.detail_split, 1)
        self.footer = label('Your portraits. Your words. Your world.', 'muted')
        main.addWidget(self.footer)
        self.outer_split.addWidget(content)
        self.outer_split.setSizes([285, 935])
        self.outer_split.setStretchFactor(1, 1)
        self.right_panel = QFrame()
        self.right_panel.setObjectName('rightPanel')
        self.right_panel.setAccessibleName('Right panel')
        self.right_panel.setMinimumWidth(180)
        self.right_panel.setMaximumWidth(450)
        panel_layout = QVBoxLayout(self.right_panel)
        panel_layout.setContentsMargins(20, 26, 20, 20)
        birth_year_label = label('Birth Year', 'sectionTitle')
        self.birth_year = QLineEdit()
        self.birth_year.setAccessibleName('Birth Year')
        birth_year_label.setBuddy(self.birth_year)
        self.birth_year.textChanged.connect(self.text_changed)
        panel_layout.addWidget(birth_year_label)
        panel_layout.addWidget(self.birth_year)
        linked_label = label('Linked', 'sectionTitle')
        self.link_combo = QComboBox()
        self.link_combo.setEditable(True)
        self.link_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.link_combo.setMinimumWidth(0)
        self.link_combo.setAccessibleName('Search characters to link')
        self.link_combo.lineEdit().setPlaceholderText('Search characters…')
        self.link_combo.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.link_combo.completer().setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.link_combo.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        linked_label.setBuddy(self.link_combo)
        self.add_link_button = QPushButton('Add link')
        self.add_link_button.clicked.connect(self.add_link)
        self.link_combo.lineEdit().returnPressed.connect(self.add_link)
        self.linked_list = QListWidget()
        self.linked_list.setAccessibleName('Linked characters')
        self.linked_list.setMaximumHeight(220)
        self.remove_link_button = QPushButton('Remove link')
        self.remove_link_button.setEnabled(False)
        self.remove_link_button.clicked.connect(self.remove_link)
        self.linked_list.itemSelectionChanged.connect(
            lambda: self.remove_link_button.setEnabled(bool(self.linked_list.selectedItems())))
        self.linked_list.itemDoubleClicked.connect(self.open_linked_character)
        panel_layout.addSpacing(20)
        panel_layout.addWidget(linked_label)
        panel_layout.addWidget(self.link_combo)
        panel_layout.addWidget(self.add_link_button)
        panel_layout.addWidget(self.linked_list)
        panel_layout.addWidget(self.remove_link_button)
        panel_layout.addStretch()
        self.outer_split.addWidget(self.right_panel)
        self.right_panel.hide()
        self._right_panel_width = 260
        self._enable_notes(False)
        self.update_top_controls()

    def toggle_right_panel(self):
        sizes = self.outer_split.sizes()
        if self.right_panel.isHidden():
            self.right_panel.show()
            self.outer_split.setSizes([sizes[0], max(1, sizes[1] - self._right_panel_width),
                                       self._right_panel_width])
        else:
            self._right_panel_width = sizes[2]
            self.right_panel.hide()
            self.outer_split.setSizes([sizes[0], sizes[1] + sizes[2], 0])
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
        hidden = self.right_panel.isHidden()
        panel_action = 'Open right panel' if hidden else 'Close right panel'
        maximize_action = 'Restore' if self.isMaximized() else 'Maximize'
        self.panel_button.setAccessibleName(panel_action)
        self.panel_button.setToolTip(panel_action)
        self.panel_button.setChecked(not hidden)
        self.maximize_button.setAccessibleName(maximize_action)
        self.maximize_button.setToolTip(maximize_action)
        names = ('panel-right', 'minus',
                 'restore' if self.isMaximized() else 'maximize', 'x')
        color = '#e3ebe2' if self.theme == 'dark' else '#39453b'
        for control, name in zip(self.top_buttons, names):
            source = (Path(__file__).parent / 'icons' / f'{name}.svg').read_text()
            pixmap = QPixmap()
            pixmap.loadFromData(source.replace('currentColor', color).encode(), 'SVG')
            control.setIcon(QIcon(pixmap))

    def _shortcuts(self):
        for sequence, action in [('Ctrl+S', lambda: self.save_current()),
                                 ('Ctrl+,', self.show_settings), ('F5', self.refresh),
                                 ('Ctrl+F', self.search.setFocus)]:
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(action)

    def _enable_notes(self, enabled: bool):
        self.editor.setEnabled(enabled)
        self.birth_year.setEnabled(enabled)
        self.link_combo.setEnabled(enabled and self.link_combo.count() > 0)
        self.add_link_button.setEnabled(self.link_combo.isEnabled())
        self.linked_list.setEnabled(enabled)

    def open_project(self, folder: Path) -> bool:
        if not self.save_current():
            return False
        try:
            folder = folder.expanduser().resolve()
            groups = discover_groups(folder)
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
        self.characters = characters
        self.image_signature = self._image_signature(characters)
        self.clear_character()
        self.search.clear()
        self.settings.setValue('group', str(group) if group else '')
        self.update_group_choices()
        folder = group or self.project
        self.setWindowTitle(f'{folder.name} — Character Builder')
        self.footer.setText(str(folder))
        self.footer.setToolTip(str(folder))
        self.populate_tree()
        self.watch_project()

    def watch_project(self):
        paths = self.watcher.directories()
        if paths:
            self.watcher.removePaths(paths)
        if self.project and self.project.is_dir():
            paths = [self.project]
            if self.group:
                paths.extend([self.group, self.group / 'Notes'])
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
        self.update_link_controls()

    def reorder_linked_tree(self):
        """Move existing rows so selection and the editor's undo history survive."""
        selected = self.tree.currentItem()
        self.tree.blockSignals(True)
        items = {}
        while self.tree.topLevelItemCount():
            item = self.tree.takeTopLevelItem(0)
            items[item.data(0, Qt.ItemDataRole.UserRole).name] = item
        for character in linked_character_order(self.characters):
            self.tree.addTopLevelItem(items[character.name])
        self.tree.setCurrentItem(selected)
        self.tree.blockSignals(False)
        self.filter_tree(self.search.text())

    def update_link_controls(self):
        self.linked_list.clear()
        self.link_combo.clear()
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
                    self.link_combo.addItem(character.name)
        self.link_combo.setCurrentIndex(-1)
        enabled = bool(self.current and self.link_combo.count() and not error_text)
        self.link_combo.setEnabled(enabled)
        self.add_link_button.setEnabled(enabled)
        self.linked_list.setToolTip(error_text or 'Double-click a linked character to open it.')

    def add_link(self):
        name = self.link_combo.currentText().strip()
        self.change_link(name, True)

    def remove_link(self):
        item = self.linked_list.currentItem()
        if item:
            self.change_link(item.text(), False)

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
        for index in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(index)
            if item.text(0) == linked_item.text():
                self.search.clear()
                self.tree.setCurrentItem(item)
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
        visible = 0
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            hidden = text.casefold() not in item.text(0).casefold()
            item.setHidden(hidden)
            visible += not hidden
        self.no_matches.setVisible(bool(text) and not visible)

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
        self.current = character
        self.original = original
        self.loading = True
        self.note_metadata, text = split_note_metadata(text)
        self.birth_year.setText(read_birth_year(self.note_metadata))
        self.editor.setPlainText(text)
        self.loading = False
        self.dirty = False
        self.title.setText(character.name)
        self.update_age()
        self.subtitle.hide()
        self.note_filename.setText(f'Notes / {character.note.name}')
        self.note_filename.setToolTip(str(character.note))
        self.save_status.setText('✓ All changes saved')
        self.save_status.setToolTip('')
        self.portrait.load(character.image)
        self._enable_notes(True)
        self.update_link_controls()
        self.setWindowTitle(f'{character.name} — {self.group.name} — Character Builder')

    def clear_character(self):
        self.current = None
        self.subtitle.show()
        self.loading = True
        self.note_metadata = ''
        self.birth_year.clear()
        self.editor.clear()
        self.loading = False
        self.dirty = False
        self.update_age()
        self.portrait.load(None)
        self._enable_notes(False)
        self.update_link_controls()
        self.note_filename.setText('MARKDOWN · .md')
        self.save_status.setText('Ready')

    def text_changed(self):
        self.update_age()
        words = len(self.editor.toPlainText().split())
        self.word_count.setText(f'{words} word' + ('' if words == 1 else 's'))
        if not self.loading and self.current:
            self.dirty = True
            self.save_status.setText('Saving…')
            self.save_current(interactive=False)

    def update_age(self):
        text = ''
        if self.current:
            try:
                birth_year = int(self.birth_year.text().strip())
            except ValueError:
                pass
            else:
                text = f'{self.year_button.year - birth_year} Years Old'
        self.portrait.age.setText(text)
        self.portrait.age.setVisible(bool(text))
        self.portrait.update()

    def save_current(self, interactive: bool = True) -> bool:
        if not self.dirty or not self.current:
            return True
        try:
            metadata = write_birth_year(self.note_metadata, self.birth_year.text())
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

    def closeEvent(self, event):
        if not self.save_current():
            event.ignore()
            return
        self.settings.setValue('geometry', self.saveGeometry())
        self.settings.sync()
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

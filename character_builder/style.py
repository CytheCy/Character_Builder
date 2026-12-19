STYLE = """
* { font-family: 'Noto Sans', 'Adwaita Sans', sans-serif; font-size: 14px; }
QMainWindow, QDialog { background: #f6f5f1; color: #292e2a; }
QWidget { color: #292e2a; }
QFrame#sidebar { background: #202d2a; border: none; }
QFrame#sidebar QLabel { color: #e5eee8; background: transparent; }
QLabel#brand { font-size: 21px; font-weight: 700; letter-spacing: -0.5px; }
QLabel#eyebrow { color: #708078; font-size: 11px; font-weight: 700; letter-spacing: 2px; }
QFrame#sidebar QLabel#eyebrow { color: #91a79b; }
QLabel#muted { color: #7a847d; font-size: 12px; }
QFrame#sidebar QLabel#muted { color: #a5b7ab; }
QLabel#title { font-family: 'Bitstream Charter', 'Noto Serif', serif; font-size: 34px; font-weight: 700; }
QLabel#sectionTitle { font-size: 17px; font-weight: 600; }
QLabel#badge { color: #56715b; background: #e7ede4; border-radius: 10px; padding: 5px 11px; font-size: 11px; }
QLineEdit, QPlainTextEdit { background: #fff; border: 1px solid #d9dfd6; border-radius: 8px; padding: 11px; selection-background-color: #c8dbb9; color: #292e2a; }
QFrame#sidebar QLineEdit { background: #2b3934; border: 1px solid #415148; color: #eef3eb; selection-background-color: #526747; }
QLineEdit:focus, QPlainTextEdit:focus { border: 1px solid #8ca779; }
QTreeWidget { background: transparent; border: none; outline: 0; color: #c8d4cb; }
QTreeWidget::item { height: 50px; border-radius: 8px; margin: 3px 0; padding-left: 9px; }
QTreeWidget::item:hover { background: #2c3c34; }
QTreeWidget::item:selected { background: #d8e7c5; color: #213329; }
QTreeWidget::branch { background: transparent; }
QPushButton, QToolButton { border: 1px solid #dce1d8; background: #fff; border-radius: 7px; padding: 8px 13px; color: #39453b; }
QPushButton:hover, QToolButton:hover { background: #e9eee3; border-color: #adbd9e; }
QPushButton:pressed, QToolButton:pressed { background: #d8e7c5; }
QPushButton:disabled { color: #929b91; background: #eeeee9; }
QFrame#titleBar { border: none; border-bottom: 1px solid #dce1d8; }
QFrame#rightPanel { background: #eceee7; border: none; border-left: 1px solid #dce1d8; }
QWidget#rightPanelContent { background: #eceee7; }
QFrame#yearPopup, QFrame#linkPickerPopup { background: #fff; border: 1px solid #adbd9e; border-radius: 8px; }
QFrame#yearPopup QLabel { color: #292e2a; }
QListView { background: #fff; color: #292e2a; border: none; outline: 0; }
QListView::item { border-radius: 5px; }
QListView::item:hover { background: #e9eee3; }
QListView::item:selected { background: #d8e7c5; color: #213329; }
QPushButton#windowAction, QPushButton#closeAction { background: transparent; border: none; border-radius: 5px; padding: 0; }
QPushButton#windowAction:hover { background: #e0e6da; }
QPushButton#windowAction:pressed { background: #cbd8c1; }
QPushButton#windowAction:checked { background: #d8e7c5; }
QPushButton#windowAction:focus, QPushButton#closeAction:focus { border: 1px solid #8ca779; }
QPushButton#closeAction:hover { background: #e9b4b4; }
QPushButton#closeAction:pressed { background: #d99a9a; }
QPushButton#primary { background: #344e3c; color: #fff; border-color: #344e3c; }
QPushButton#primary:hover { background: #46634b; }
QFrame#sidebar QPushButton { text-align: left; color: #e0e9df; background: #2b3c33; border-color: #43574a; padding: 11px 14px; }
QFrame#sidebar QPushButton:hover { background: #3b5140; }
QFrame#sidebar QPushButton#sidebarAction { padding: 0; text-align: center; }
QFrame#sidebar QPushButton#sidebarAction:focus { border-color: #a1bf8c; }
QFrame#sidebar QPushButton#editCharacterName { padding: 0; border: none; background: transparent; color: #213329; }
QFrame#sidebar QPushButton#editCharacterName:hover { background: #bdd5a8; }
QFrame#card { background: #fff; border: 1px solid #e0e3da; border-radius: 12px; }
QFrame#linkedBox, QFrame#parentsBox, QFrame#childrenBox { border: 1px solid #dfe3d7; border-radius: 8px; }
QPushButton#showParentButton { padding: 0; }
QPushButton#linkPickerButton { padding: 0; font-size: 22px; }
QFrame#portrait { background: #eceee7; border: 1px solid #dfe3d7; border-radius: 12px; }
QTextEdit { background: transparent; color: #333e34; border: none; selection-background-color: #d8e7c5; font-size: 15px; }
QSplitter::handle { background: transparent; }
QSplitter::handle:hover { background: #d8e0ce; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: #a9b5a0; min-height: 25px; border-radius: 3px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QStatusBar { color: #75816f; background: #f6f5f1; font-size: 11px; }
QToolTip { color: #eef2e9; background: #26362b; border: none; padding: 5px; }
QComboBox { background: #fff; color: #292e2a; border: 1px solid #d9dfd6; border-radius: 8px; padding: 10px 14px; min-width: 140px; }
QComboBox:focus { border-color: #8ca779; }
QComboBox QAbstractItemView { background: #fff; color: #292e2a; selection-background-color: #d8e7c5; selection-color: #213329; outline: 0; }
QFrame#sidebar QComboBox { background: #2b3934; color: #eef3eb; border-color: #415148; min-width: 0; }
QFrame#sidebar QComboBox:hover { border-color: #8ca779; }
"""

DARK_STYLE = """
QMainWindow, QDialog { background: #18231f; color: #e3ebe2; }
QWidget { color: #e3ebe2; }
QFrame#sidebar { background: #111c18; }
QLabel#eyebrow { color: #a0b294; }
QLabel#muted { color: #a1b1a3; }
QLabel#badge { color: #c6dcb7; background: #304331; }
QLineEdit, QPlainTextEdit, QComboBox { background: #25332c; color: #e3ebe2; border-color: #465848; selection-background-color: #526747; }
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: #a1bf8c; }
QComboBox QAbstractItemView { background: #25332c; color: #e3ebe2; selection-background-color: #d8e7c5; selection-color: #213329; }
QPushButton, QToolButton { background: #2b3c31; color: #e3ebe2; border-color: #465848; }
QPushButton:hover, QToolButton:hover { background: #3b5140; border-color: #77906b; }
QPushButton:pressed, QToolButton:pressed { background: #46634b; }
QPushButton:disabled { color: #839184; background: #243027; border-color: #354336; }
QFrame#titleBar { border-bottom-color: #3a4a3c; }
QFrame#rightPanel { background: #212f27; border-left-color: #3a4a3c; }
QFrame#yearPopup, QFrame#linkPickerPopup { background: #25332c; border-color: #77906b; }
QFrame#yearPopup QLabel { color: #e3ebe2; }
QListView { background: #25332c; color: #e3ebe2; }
QListView::item:hover { background: #3b5140; }
QPushButton#windowAction:hover { background: #3b5140; }
QPushButton#windowAction:pressed { background: #46634b; }
QPushButton#windowAction:checked { background: #46634b; }
QPushButton#closeAction:hover { background: #8b3b40; }
QPushButton#closeAction:pressed { background: #a3494e; }
QPushButton#primary { background: #d8e7c5; color: #213329; border-color: #d8e7c5; }
QPushButton#primary:hover { background: #e7f1da; }
QFrame#card { background: #212f27; border-color: #3a4a3c; }
QFrame#linkedBox, QFrame#parentsBox, QFrame#childrenBox { border-color: #3a4a3c; }
QFrame#portrait { background: #1e2c24; border-color: #3a4a3c; }
QWidget#rightPanelContent { background: #1e2c24; }
QTextEdit { color: #e3ebe2; selection-background-color: #526747; }
QSplitter::handle:hover { background: #465848; }
QScrollBar::handle:vertical { background: #6a8064; }
QStatusBar { background: #18231f; color: #a1b1a3; }
"""


def theme_stylesheet(theme: str) -> str:
    return STYLE + (DARK_STYLE if theme == 'dark' else '')


def theme_palette(theme: str):
    """Keep unstyled Qt controls and Markdown rendering consistent with the theme."""
    from PySide6.QtGui import QColor, QPalette

    dark = theme == 'dark'
    palette = QPalette()
    colors = {
        'Window': '#18231f' if dark else '#f6f5f1',
        'WindowText': '#e3ebe2' if dark else '#292e2a',
        'Base': '#212f27' if dark else '#ffffff',
        'AlternateBase': '#25332c' if dark else '#eceee7',
        'Text': '#e3ebe2' if dark else '#292e2a',
        'Button': '#2b3c31' if dark else '#ffffff',
        'ButtonText': '#e3ebe2' if dark else '#39453b',
        'Highlight': '#526747' if dark else '#d8e7c5',
        'HighlightedText': '#ffffff' if dark else '#213329',
        'PlaceholderText': '#a1b1a3' if dark else '#778471',
        'Link': '#b9dba4' if dark else '#416934',
        'LinkVisited': '#c4b6db' if dark else '#715389',
        'ToolTipBase': '#26362b',
        'ToolTipText': '#eef2e9',
    }
    for role, color in colors.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(color))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text,
                     QColor('#839184' if dark else '#929b91'))
    palette.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText,
                     QColor('#839184' if dark else '#929b91'))
    return palette


def markdown_theme(theme: str) -> dict[str, str]:
    """Semantic colors used by MDPad's in-place Markdown renderer."""
    dark = theme == 'dark'
    text = '#e3ebe2' if dark else '#333e34'
    accent = '#b9dba4' if dark else '#416934'
    secondary = '#a1b1a3' if dark else '#708078'
    return {
        'text': text,
        'secondary': secondary,
        'editor': '#212f27' if dark else '#ffffff',
        'elevated': '#2b3c31' if dark else '#eceee7',
        'border': '#465848' if dark else '#d9dfd6',
        'md_marker': secondary,
        'md_link': accent,
        'md_code': '#dfc9a2' if dark else '#76552e',
        'md_code_background': '#18231f' if dark else '#f0f2ec',
        'md_quote': secondary,
        'md_heading': accent,
        'md_heading_secondary': '#c6dcb7' if dark else '#56715b',
        'md_rule': '#77906b' if dark else '#adbd9e',
        'md_list': accent,
        'md_checkbox': accent,
        'md_bold': text,
        'md_italic': text,
        'md_bracketed': '#c4b6db' if dark else '#715389',
    }

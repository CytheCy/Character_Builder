"""In-place Markdown presentation adapted from md_pad's editor.

Keep source characters intact; formatting and painted panels affect display only.
This module is bundled so installations do not depend on the md_pad checkout.
"""
from functools import lru_cache
from pathlib import Path
import re

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QColor, QClipboard, QDesktopServices, QFont, QPainter, QPainterPath,
    QTextBlockFormat, QTextBlockUserData, QTextCharFormat, QTextCursor,
    QTextDocument, QTextFormat, QSyntaxHighlighter,
)
from PySide6.QtWidgets import QApplication, QFrame, QTextEdit, QToolTip
from PySide6.QtSvg import QSvgRenderer

DEFAULT_FONT_SIZE = 12


@lru_cache(maxsize=32)
def boxicon(name: str, color: str) -> QSvgRenderer:
    """Load a bundled Boxicons SVG with the current theme color."""
    source = (Path(__file__).resolve().parent / "markdown_icons" / f"bx-{name}.svg").read_text()
    source = source.replace("<svg ", f'<svg fill="{color}" ', 1)
    return QSvgRenderer(source.encode())


def fmt(color: str | None = None, *, bold: bool = False, italic: bool = False,
        size: float | None = None, family: str | None = None) -> QTextCharFormat:
    result = QTextCharFormat()
    if color:
        result.setForeground(QColor(color))
    if bold:
        result.setFontWeight(QFont.Weight.Bold)
    if italic:
        result.setFontItalic(True)
    if size:
        result.setFontPointSize(size)
    if family:
        result.setFontFamilies([family])
    return result


def web_link_at(text: str, offset: int, markdown: bool = True) -> str | None:
    """Find a web link at a character offset in one source line."""
    if markdown:
        for code in re.finditer(r"(?<!`)(`+)([^`\n]+)\1(?!`)", text):
            if code.start() <= offset < code.end():
                return None
        for match in re.finditer(r"(?<!!)\[([^\]\n]+)\]\(", text):
            if not match.start(1) <= offset < match.end(1):
                continue
            start = match.end()
            depth = 1
            for end in range(start, len(text)):
                if text[end] == '(':
                    depth += 1
                elif text[end] == ')':
                    depth -= 1
                    if depth == 0:
                        url = text[start:end]
                        if re.fullmatch(r'(?:https?://|www\.)[^\s]+', url):
                            return url if url.startswith('http') else 'https://' + url
                        return None
    for match in re.finditer(r"(?:https?://|www\.)[^\s<>\[\]`]+", text):
        url = match.group().rstrip('.,;:!?]}')
        while url.endswith(')') and url.count(')') > url.count('('):
            url = url[:-1]
        end = match.start() + len(url)
        if match.start() <= offset < end:
            return url if url.startswith('http') else 'https://' + url
    return None


def table_cells(line: str):
    """Return cell and pipe spans, ignoring escaped and code-span pipes."""
    pipes = []
    code_run = 0
    index = 0
    while index < len(line):
        char = line[index]
        if char == '\\':
            start = index
            while index < len(line) and line[index] == '\\':
                index += 1
            if (index - start) % 2 and index < len(line):
                index += 1
            continue
        if char == '`':
            end = index
            while end < len(line) and line[end] == '`':
                end += 1
            run = end - index
            if code_run == run:
                code_run = 0
            elif not code_run and line.find('`' * run, end) != -1:
                code_run = run
            index = end
            continue
        if char == '|' and not code_run:
            pipes.append(index)
        index += 1
    if not pipes:
        return None
    starts = [0] + [pipe + 1 for pipe in pipes]
    ends = pipes + [len(line)]
    cells = list(zip(starts, ends))
    if not line[:pipes[0]].strip():
        cells.pop(0)
    if not line[pipes[-1] + 1:].strip():
        cells.pop()
    return (cells, pipes) if cells else None


def table_alignment(line: str):
    parsed = table_cells(line)
    if parsed is None:
        return None
    cells, _ = parsed
    if not cells:
        return None
    alignment = []
    for start, end in cells:
        marker = line[start:end].strip()
        if not re.fullmatch(r':?-+:?', marker):
            return None
        alignment.append('center' if marker.startswith(':') and marker.endswith(':')
                         else 'right' if marker.endswith(':') else 'left')
    return alignment


class HeadingBlockData(QTextBlockUserData):
    """Cached heading recognition and fence context for one source paragraph."""

    def __init__(self, in_code=None, out_code=None):
        super().__init__()
        self.in_code = in_code
        self.out_code = out_code
        self.panel = None
        self.spelling = None


class PanelBlock:
    """Live paragraph and reusable presentation objects for code or a table row."""

    def __init__(self, block, text, state, kind):
        self.block = block
        self.text = text
        self.state = state
        self.kind = kind
        self.code_selections = None
        self.table_selection = None
        self.docs = None
        self.parity = None


class MarkdownHighlighter(QSyntaxHighlighter):
    """Style source text in place, keeping every Markdown character editable."""

    def __init__(self, document, theme, editor=None):
        super().__init__(document)
        self.enabled = True
        self.editor = editor
        self.active_block = editor.textCursor().block() if editor else None
        self.active_code_panel = None
        if editor:
            editor.highlighter = self
            editor.cursorPositionChanged.connect(self.update_active_block)
            editor.sourceChanged.connect(editor.schedule_code_panel_update)
        self.update_colors(theme)

    def rehighlight(self):
        super().rehighlight()
        # A full highlight can clear offscreen block layouts without Qt
        # invalidating their cached heights. Reflow the whole document so
        # later paragraphs retain their height and remain scrollable.
        document = self.document()
        if document is not None:
            document.markContentsDirty(0, document.characterCount())

    def update_active_block(self):
        if self.document() is None:
            return
        block = None if self.editor._cursor_dismissed else self.editor.textCursor().block()
        if block == self.active_block:
            return
        document = self.document()
        was_modified = document.isModified()
        previous = self.active_block
        self.active_block = block
        if (self.editor._table_edit_position is not None
                and (block is None or block.position() != self.editor._table_edit_position)):
            self.editor._table_edit_position = None
        if previous is not None and previous.isValid():
            self.rehighlightBlock(previous)
        if block is not None:
            self.rehighlightBlock(block)
        self.sync_active_code_panel()
        # Rehighlighting after block-format changes can mark Qt's document dirty.
        # Cursor movement only changes the display, never the note itself.
        if document.isModified() != was_modified:
            document.setModified(was_modified)
        self.editor.viewport().update()

    def sync_active_code_panel(self):
        if not self.editor:
            return
        position = self.editor.textCursor().block().position()
        active = None if self.editor._cursor_dismissed else next(
            ((start, end) for start, end in self.editor.code_panels
             if start <= position <= end), None)
        if active == self.active_code_panel:
            return
        previous = self.active_code_panel
        self.active_code_panel = active
        for panel in (previous, active):
            if panel:
                for fence_position in set(panel):
                    self.rehighlightBlock(self.document().findBlock(fence_position))

    def code_fence_is_active(self):
        panel = self.active_code_panel
        return panel is not None and self.currentBlock().position() in panel

    def update_colors(self, theme):
        self.theme = theme
        self.muted = theme['md_marker']
        self.accent = theme['md_link']
        self.code = theme['md_code']
        self.quote = theme['md_quote']
        self.rehighlight()
        if self.editor:
            self.editor.update_code_panels()

    def code_format(self):
        style = fmt(self.code, family="monospace")
        style.setBackground(QColor(self.theme['md_code_background']))
        return style

    def code_block_format(self):
        return fmt(self.theme['text'], family="monospace")

    def collapsed_marker_format(self):
        marker = QTextCharFormat()
        marker.setForeground(QColor(Qt.GlobalColor.transparent))
        marker.setFontPointSize(0.01)
        marker.setFontLetterSpacingType(QFont.SpacingType.PercentageSpacing)
        marker.setFontLetterSpacing(1)
        return marker

    def source_format(self, start, length, style):
        # Python regex offsets count code points; Qt counts UTF-16 units.
        offset = len(self.block_text[:start].encode('utf-16-le')) // 2
        count = len(self.block_text[start:start + length].encode('utf-16-le')) // 2
        self.setFormat(offset, count, style)

    def highlightBlock(self, text: str):  # noqa: N802 (Qt API)
        self.highlight_source_block(text)
        if self.editor is not None:
            self.editor.record_panel_block(self.currentBlock(), text)

    def highlight_source_block(self, text):
        self.block_text = text
        self.setCurrentBlockState(0)
        if not self.enabled:
            return
        if self.previousBlockState() == 1:
            self.setCurrentBlockState(1)
            self.source_format(0, len(text), self.code_block_format())
            closing_fence = re.match(r"^\s*(`{3,}|~{3,})", text)
            if closing_fence:
                self.setCurrentBlockState(0)
                self.source_format(0, len(text), fmt(self.muted, family="monospace"))
                if (closing_fence.group(1).startswith('`')
                        and not self.code_fence_is_active()):
                    self.source_format(0, len(text), fmt(Qt.GlobalColor.transparent, family="monospace"))
            return

        fence = re.match(r"^\s*(`{3,}|~{3,})", text)
        if fence:
            self.setCurrentBlockState(1)
            self.source_format(0, len(text), fmt(self.muted, family="monospace"))
            if (fence.group(1).startswith('`')
                    and not self.code_fence_is_active()):
                self.source_format(0, len(text), fmt(Qt.GlobalColor.transparent, family="monospace"))
            return

        table = None
        parsed = table_cells(text)
        previous = self.previousBlockState()
        if parsed is not None:
            cells, pipes = parsed
            next_block = self.currentBlock().next()
            next_alignment = (table_alignment(next_block.text())
                              if next_block.isValid() else None)
            if next_alignment is not None and len(cells) == len(next_alignment):
                table = 'header'
                self.setCurrentBlockState(2)
            elif (previous == 2 and table_alignment(text) is not None
                  and len(cells) == len(table_cells(self.currentBlock().previous().text())[0])):
                table = 'delimiter'
                self.setCurrentBlockState(3)
            elif previous in (3, 4):
                table = 'body'
                self.setCurrentBlockState(4)

        heading = re.match(r"^(#{1,6})(\s+)(.*)$", text) if table is None else None
        if heading:
            level = len(heading.group(1))
            font = self.document().defaultFont()
            points = font.pointSizeF()
            if points <= 0:
                # Character Builder's stylesheet specifies pixels, unlike MDPad's points.
                dpi = self.editor.logicalDpiY() if self.editor else 96
                points = font.pixelSize() * 72 / dpi if font.pixelSize() > 0 else DEFAULT_FONT_SIZE
            size = [25, 21, 18, 16, 14, 13][level - 1] * points / DEFAULT_FONT_SIZE
            self.source_format(0, len(text), fmt(self.theme['md_heading'] if level <= 2 else self.theme['md_heading_secondary'], bold=True, size=size))
            marker = fmt(self.muted, size=size)
            if self.currentBlock() != self.active_block and heading.group(3).strip():
                # Collapse the prefix visually without changing the Markdown source.
                marker.setForeground(QColor(Qt.GlobalColor.transparent))
                marker.setFontPointSize(0.01)
                marker.setFontLetterSpacingType(QFont.SpacingType.PercentageSpacing)
                marker.setFontLetterSpacing(1)
            self.source_format(0, heading.end(2), marker)
        elif table:
            if table == 'header':
                self.source_format(0, len(text), fmt(self.theme['md_heading_secondary'], bold=True))
            elif table == 'delimiter':
                self.source_format(0, len(text), fmt(self.muted))
            for pipe in pipes:
                self.source_format(pipe, 1, fmt(self.muted))
        elif re.match(r"^ {0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})$", text):
            marker = (self.collapsed_marker_format() if self.currentBlock() != self.active_block
                      else fmt(self.theme['md_rule']))
            self.source_format(0, len(text), marker)
        else:
            lead = re.match(r"^(\s*(?:>\s*|[-*+]\s+|\d+[.)]\s+|\[[ xX]\]\s+)+)", text)
            if lead:
                self.source_format(0, lead.end(), fmt(self.theme['md_list']))
                list_marker = re.match(r"^(?:[-*+] |\d+[.)] )", text)
                if list_marker and self.currentBlock() != self.active_block:
                    marker = QTextCharFormat()
                    marker.setForeground(QColor(Qt.GlobalColor.transparent))
                    marker.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
                    marker.setFontLetterSpacing(5)
                    self.source_format(0, list_marker.end(), marker)
                checkbox = re.search(r'\[[ xX]\]', lead.group(1))
                if checkbox:
                    self.source_format(checkbox.start(), 3, fmt(self.theme['md_checkbox']))
                if ">" in lead.group(1):
                    self.source_format(lead.end(), len(text) - lead.end(), fmt(self.quote))

        # Format emphasis content while collapsing its source marks off the active line.
        code_matches = list(re.finditer(r"(?<!`)(`+)([^`\n]+)\1(?!`)", text))
        code_spans = [(m.start(), m.end()) for m in code_matches]
        for pattern, styled in (
            (r"(?<!\*)\*\*([^*\n]+)\*\*(?!\*)|__([^_\n]+)__", fmt(self.theme['md_bold'], bold=True)),
            (r"(?<!\*)\*([^*\n]+)\*(?!\*)|(?<!_)_([^_\n]+)_(?!_)", fmt(self.theme['md_italic'], italic=True)),
        ):
            for match in re.finditer(pattern, text):
                if any(match.start() < end and start < match.end()
                       for start, end in code_spans):
                    continue
                content = 1 if match.start(1) != -1 else 2
                self.source_format(match.start(content),
                                   match.end(content) - match.start(content), styled)
                marker = fmt(self.muted)
                if self.currentBlock() != self.active_block:
                    marker = self.collapsed_marker_format()
                self.source_format(match.start(), match.start(content) - match.start(), marker)
                self.source_format(match.end(content), match.end() - match.end(content), marker)

        for match in code_matches:
            self.source_format(match.start(), match.end() - match.start(), self.code_format())
            if self.currentBlock() != self.active_block:
                marker = self.collapsed_marker_format()
                self.source_format(match.start(), match.start(2) - match.start(), marker)
                self.source_format(match.end(2), match.end() - match.end(2), marker)
        for match in re.finditer(r"!?\[[^\]\n]+\]\([^\)\n]+\)", text):
            self.source_format(match.start(), match.end() - match.start(), fmt(self.accent))
        # Bracketed prose has its own color, including link labels. Leave code
        # spans and task checkboxes to their existing semantic formats.
        for match in re.finditer(r"(?<!\\)\[[^\[\]\n]+\]", text):
            if match.group() in ('[ ]', '[x]', '[X]'):
                continue
            if any(match.start() < end and start < match.end()
                   for start, end in code_spans):
                continue
            self.source_format(match.start(), match.end() - match.start(),
                               fmt(self.theme['md_bracketed']))
        if table and (self.editor is None or
                      self.editor._table_edit_position != self.currentBlock().position()):
            self.source_format(0, len(text), fmt(Qt.GlobalColor.transparent))


class NoteEditor(QTextEdit):
    sourceChanged = Signal()
    modificationChanged = Signal(bool)
    sourceEdited = Signal(int, int, int)
    documentAboutToChange = Signal()
    fontSizeChangeRequested = Signal(int)

    def __init__(self):
        super().__init__()
        self._formatting_document = False
        self.paragraph_spacing = 0
        self._cursor_dismissed = False
        self._highlight_neighbors = []
        self._panel_blocks = {}
        self._panels_dirty = False
        self._panel_full_update = True
        self.document().contentsChange.connect(self.on_contents_change)
        self.document().modificationChanged.connect(self.modificationChanged)
        self.max_page_width = 0
        self._spelling_selections = []
        self._code_selections = []
        self._table_selections = []
        self._find_selections = []
        self.code_panels = []
        self.table_regions = []
        self._table_edit_position = None
        self._copy_pressed_panel = None
        self._hovered_code_panel = None
        self._hovered_link = False
        self._pressed_link = None
        self._code_update_timer = QTimer(self)
        self._code_update_timer.setSingleShot(True)
        self._code_update_timer.timeout.connect(self.flush_panel_update)
        self.setAcceptDrops(True)
        self.setAcceptRichText(False)
        self.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self.setPlaceholderText("Start writing…")
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.viewport().setMouseTracking(True)
        self.viewport().installEventFilter(self)
        # Leave room for code panels while keeping prose in its original position.
        self.document().setDocumentMargin(24)
        self.setViewportMargins(26, 10, 26, 10)
        self._updating_scroll_range = False
        self.verticalScrollBar().rangeChanged.connect(self.update_scroll_range)
        self.document().documentLayout().documentSizeChanged.connect(self.update_scroll_range)
        self.update_scroll_range()

    def update_scroll_range(self, *_):
        """Leave half a viewport of scroll space after the actual document."""
        if self._updating_scroll_range:
            return
        self._updating_scroll_range = True
        try:
            height = self.viewport().height()
            document_height = self.document().documentLayout().documentSize().height()
            maximum = max(0, round(document_height) - height + height // 2)
            self.verticalScrollBar().setRange(0, maximum)
        finally:
            self._updating_scroll_range = False

    def setExtraSelections(self, selections):  # noqa: N802 (Qt API)
        self._spelling_selections = list(selections)
        self.refresh_extra_selections()

    def block_data(self, block):
        cache = block.userData()
        if not isinstance(cache, HeadingBlockData):
            cache = HeadingBlockData()
            block.setUserData(cache)
        return cache

    def on_contents_change(self, position, removed, added):
        # Syntax highlighting emits textChanged even when no source changed.
        # contentsChange reports character edits separately from that display work.
        if not self._formatting_document and (removed or added):
            document = self.document()
            # Qt highlights the edited range and propagates changed block states.
            # Table recognition also looks ahead one line, so refresh the range's
            # neighbors after Qt finishes processing the edit. QTextBlocks follow
            # intervening edits while the zero-delay panel update is queued.
            first = document.findBlock(position)
            last = document.findBlock(position + added)
            self._highlight_neighbors.extend((first.previous(), last.next()))
            self.sourceEdited.emit(position, removed, added)
            self.sourceChanged.emit()

    def setPlainText(self, text):  # noqa: N802 (Qt API)
        old_document = self.document()
        removed = old_document.characterCount() - 1
        self.documentAboutToChange.emit()
        old_document.contentsChange.disconnect(self.on_contents_change)
        self.reset_document_state()
        highlighter = getattr(self, 'highlighter', None)
        if highlighter is not None:
            highlighter.setParent(self)
            highlighter.setDocument(None)
        document = QTextDocument(self)
        document.setDefaultFont(old_document.defaultFont())
        document.setDocumentMargin(old_document.documentMargin())
        document.setPlainText(text)
        old_document.modificationChanged.disconnect(self.modificationChanged)
        # Swap complete documents rather than deleting live paragraphs inside
        # QTextEdit's current document while its layout and cursors are active.
        old_document.setParent(None)
        self.setDocument(document)
        document.documentLayout().documentSizeChanged.connect(self.update_scroll_range)
        old_document.setParent(self)
        document.contentsChange.connect(self.on_contents_change)
        document.modificationChanged.connect(self.modificationChanged)
        self.set_paragraph_spacing(self.paragraph_spacing)
        if highlighter is not None:
            highlighter.setDocument(document)
            highlighter.update_active_block()
            highlighter.rehighlight()
        self.sourceEdited.emit(0, removed, document.characterCount() - 1)
        self.sourceChanged.emit()
        # Let source consumers release old block/cursor references first.
        old_document.deleteLater()
        self.update_scroll_range()

    def clear(self):
        self.setPlainText('')

    def reset_document_state(self):
        """Release presentation state before Qt removes the old paragraphs."""
        self._code_update_timer.stop()
        self._highlight_neighbors.clear()
        self._panel_blocks.clear()
        self._panels_dirty = True
        self._table_edit_position = None
        self._panel_full_update = True
        self.code_panels = []
        self.table_regions = []
        self._copy_pressed_panel = None
        self._hovered_code_panel = None
        self._hovered_link = False
        self._pressed_link = None
        self.viewport().unsetCursor()
        highlighter = getattr(self, 'highlighter', None)
        if highlighter is not None:
            highlighter.active_block = None
            highlighter.active_code_panel = None
        self._code_selections = []
        self._table_selections = []
        self._find_selections = []
        self._spelling_selections = []
        self.refresh_extra_selections()

    def refresh_extra_selections(self):
        super().setExtraSelections(
            self._code_selections + self._table_selections
            + self._find_selections + self._spelling_selections)

    def extraSelections(self):  # noqa: N802 (Qt API)
        return self._spelling_selections

    def schedule_code_panel_update(self, full=False):
        self._panel_full_update |= full
        self._code_update_timer.start(0)

    def flush_panel_update(self):
        self.update_code_panels(full=self._panel_full_update)

    def record_panel_block(self, block, text):
        """QSyntaxHighlighter already visits changed paragraphs and state propagation."""
        state = block.userState()
        kind = ('table' if state in (2, 3, 4) else
                'code' if state == 1 or block.previous().userState() == 1 else None)
        cache = block.userData()
        old = cache.panel if isinstance(cache, HeadingBlockData) else None
        if kind is None:
            if old is not None:
                self._panel_blocks.pop(id(old), None)
                cache.panel = None
                self._panels_dirty = True
            return
        if old is not None and (old.text, old.state, old.kind) == (text, state, kind):
            return
        if not isinstance(cache, HeadingBlockData):
            cache = HeadingBlockData()
            block.setUserData(cache)
        if old is not None:
            self._panel_blocks.pop(id(old), None)
        record = PanelBlock(block, text, state, kind)
        cache.panel = record
        self._panel_blocks[id(record)] = record
        self._panels_dirty = True

    def update_code_panels(self, full=True):
        # An explicit rebuild also consumes any previously queued request.
        self._code_update_timer.stop()
        self._panel_full_update = False
        highlighter = getattr(self, 'highlighter', None)
        neighbors, self._highlight_neighbors = self._highlight_neighbors, []
        if highlighter is not None and highlighter.enabled:
            was_modified = self.document().isModified()
            blocks = {block.position(): block for block in neighbors if block.isValid()}
            for position in sorted(blocks):
                block = blocks[position]
                if block.userState() in (2, 3, 4) or table_cells(block.text()) is not None:
                    highlighter.rehighlightBlock(block)
            self.document().setModified(was_modified)
        # Global appearance/layout changes explicitly rebuild presentation. Edits
        # use records maintained by the highlighter, without walking prose blocks.
        if highlighter is not None and highlighter.enabled and full:
            block = self.document().firstBlock()
            while block.isValid():
                self.record_panel_block(block, block.text())
                block = block.next()
        for key, record in list(self._panel_blocks.items()):
            cache = record.block.userData() if record.block.isValid() else None
            owns_record = isinstance(cache, HeadingBlockData) and cache.panel is record
            if not owns_record or highlighter is None or not highlighter.enabled:
                if owns_record:
                    cache.panel = None
                del self._panel_blocks[key]
                self._panels_dirty = True
        records = sorted(self._panel_blocks.values(), key=lambda record: record.block.position())
        selections_changed = full or self._panels_dirty
        self._panels_dirty = False
        self.code_panels = []
        self._code_selections = []
        self._table_selections = []
        if highlighter is not None and highlighter.enabled:
            opening = None
            for record in records:
                block = record.block
                if full:
                    record.code_selections = record.table_selection = record.docs = None
                if record.kind == 'table':
                    # Alternating row shading follows paragraph numbering.
                    parity = block.blockNumber() % 2 if record.state == 4 else 0
                    if record.table_selection is None or record.parity != parity:
                        selection = QTextEdit.ExtraSelection()
                        selection.cursor = QTextCursor(block)
                        shade = QColor(highlighter.theme['elevated'])
                        if parity:
                            shade.setAlpha(110)
                        # Assign a format value so no wrapper around the
                        # embedded ExtraSelection member survives until exit.
                        style = QTextCharFormat()
                        style.setBackground(shade)
                        style.setProperty(QTextFormat.Property.FullWidthSelection, True)
                        selection.format = style
                        record.table_selection = selection
                        record.parity = parity
                        selections_changed = True
                    self._table_selections.append(record.table_selection)
                    continue
                if record.code_selections is None:
                    record.code_selections = self.code_block_selections(block)
                    selections_changed = True
                self._code_selections.extend(record.code_selections)
                if opening is None and record.state == 1 and re.match(
                        r"^\s*(?:`{3,}|~{3,})", record.text):
                    opening = block
                if opening is not None and (record.state == 0 or not block.next().isValid()):
                    self.code_panels.append((opening.position(), block.position()))
                    opening = None
            self.update_table_regions(records)
        else:
            self.table_regions = []
        if selections_changed:
            self.refresh_extra_selections()
        if self._hovered_code_panel not in self.code_panels:
            self._hovered_code_panel = None
            self.viewport().unsetCursor()
        if highlighter is not None:
            was_modified = self.document().isModified()
            highlighter.sync_active_code_panel()
            self.document().setModified(was_modified)
        if selections_changed:
            self.viewport().update()

    def code_block_selections(self, block):
        selections = []
        self.document().documentLayout().blockBoundingRect(block)
        layout = block.layout()
        for index in range(max(1, layout.lineCount())):
            line = layout.lineAt(index) if layout.lineCount() else None
            offset = line.textStart() + (1 if line.textLength() > 1 else 0) if line else 0
            selection = QTextEdit.ExtraSelection()
            selection.cursor = QTextCursor(block)
            selection.cursor.setPosition(block.position() + offset)
            style = QTextCharFormat()
            style.setBackground(QColor(self.highlighter.theme['md_code_background']))
            style.setProperty(QTextFormat.Property.FullWidthSelection, True)
            selection.format = style
            selections.append(selection)
        return selections

    def table_cell_documents(self, record):
        docs = []
        for start, end in table_cells(record.text)[0]:
            cell = record.text[start:end].strip()
            doc = QTextDocument()
            doc.setDocumentMargin(0)
            doc.setDefaultFont(self.font())
            doc.setMarkdown(cell, QTextDocument.MarkdownFeature.MarkdownDialectGitHub)
            content = QTextCursor(doc)
            content.select(QTextCursor.SelectionType.Document)
            style = fmt(self.highlighter.theme['md_heading_secondary']
                        if record.state == 2 else self.highlighter.theme['text'],
                        bold=record.state == 2)
            content.mergeCharFormat(style)
            docs.append(doc)
        return docs

    def update_table_regions(self, records):
        self.table_regions = []
        index = 0
        while index < len(records):
            record = records[index]
            if record.state != 2 or index + 1 >= len(records):
                index += 1
                continue
            delimiter = records[index + 1]
            if delimiter.state != 3 or record.block.next() != delimiter.block:
                index += 1
                continue
            alignment = table_alignment(delimiter.text)
            rows = []
            while index < len(records) and records[index].kind == 'table':
                current = records[index]
                if current.state != 3:
                    if current.docs is None:
                        current.docs = self.table_cell_documents(current)
                    rows.append((current.block.position(), current.docs))
                index += 1
                if index < len(records) and current.block.next() != records[index].block:
                    break
            self.table_regions.append((delimiter.block.position(), alignment, rows))

    def clean_whitespace(self):
        self.replace_source_matches(r" {2,}|\n(?:[ \t]*\n)+",
                                    lambda match: '\n' if match.group().startswith('\n') else ' ')

    def remove_list_formatting(self):
        self.replace_source_matches(
            r"(?m)^([ \t]*)(?:[-+*]|\d+[.)])[ \t]+(?:\[[ xX]\][ \t]+)?",
            lambda match: match.group(1))

    def replace_source_matches(self, pattern, replacement):
        """Edit selected source (or the whole note) as one undoable action."""
        original_cursor = self.textCursor()
        cursor = QTextCursor(original_cursor)
        if not cursor.hasSelection():
            cursor.select(QTextCursor.SelectionType.Document)
        start = cursor.selectionStart()
        source = cursor.selectedText().replace('\u2029', '\n')
        matches = list(re.finditer(pattern, source))
        if not matches:
            return
        cursor.beginEditBlock()
        for match in reversed(matches):
            # Qt positions count UTF-16 units, including both halves of emoji.
            first = start + len(source[:match.start()].encode('utf-16-le')) // 2
            last = first + len(match.group().encode('utf-16-le')) // 2
            cursor.setPosition(first)
            cursor.setPosition(last, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(replacement(match))
        cursor.endEditBlock()
        self.setTextCursor(original_cursor)

    def keyPressEvent(self, event):  # noqa: N802 (Qt API)
        modifiers = event.modifiers()
        if modifiers in (Qt.KeyboardModifier.ControlModifier,
                         Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            if event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
                self.fontSizeChangeRequested.emit(1)
                event.accept()
                return
        if modifiers == Qt.KeyboardModifier.ControlModifier:
            actions = {
                Qt.Key.Key_Minus: lambda: self.fontSizeChangeRequested.emit(-1),
                Qt.Key.Key_Backslash: self.clean_whitespace,
                Qt.Key.Key_Slash: self.remove_list_formatting,
            }
            action = actions.get(event.key())
            if action is not None:
                action()
                event.accept()
                return
        if (getattr(self, 'highlighter', None) is not None
                and self.highlighter.enabled and not self.textCursor().hasSelection()
                and self.textCursor().block().userState() in (2, 4)):
            self._table_edit_position = self.textCursor().block().position()
            self.highlighter.rehighlightBlock(self.textCursor().block())
            if event.key() == Qt.Key.Key_Tab and event.modifiers() in (
                    Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier):
                if self.move_table_cell(event.modifiers() == Qt.KeyboardModifier.ShiftModifier):
                    event.accept()
                    return
            if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                    and event.modifiers() == Qt.KeyboardModifier.NoModifier
                    and self.textCursor().block().userState() == 4
                    and self.textCursor().atBlockEnd()):
                self.insert_table_row(self.textCursor().block())
                event.accept()
                return
        if (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() == Qt.KeyboardModifier.NoModifier):
            cursor = self.textCursor()
            if not cursor.hasSelection():
                line = cursor.block().text()
                bullet = re.match(r"^([-*+]) ", line)
                numbered = re.match(r"^(\d+)([.)]) ", line)
                marker = bullet or numbered
                if marker and cursor.positionInBlock() >= marker.end():
                    if line == marker.group(0):
                        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock,
                                            QTextCursor.MoveMode.KeepAnchor)
                        cursor.removeSelectedText()
                    else:
                        if numbered:
                            number = str(int(numbered.group(1)) + 1).zfill(len(numbered.group(1)))
                            next_marker = number + numbered.group(2) + ' '
                        else:
                            next_marker = bullet.group(0)
                        cursor.insertText("\n" + next_marker)
                    self.setTextCursor(cursor)
                    event.accept()
                    return
        super().keyPressEvent(event)

    def set_table_cell_cursor(self, block, cell):
        start, end = cell
        text = block.text()
        start += len(text[start:end]) - len(text[start:end].lstrip())
        offset = len(text[:start].encode('utf-16-le')) // 2
        cursor = QTextCursor(block)
        cursor.setPosition(block.position() + offset)
        self._table_edit_position = block.position()
        self.setTextCursor(cursor)
        self.highlighter.rehighlightBlock(block)

    def insert_table_row(self, after_block):
        parsed = table_cells(after_block.text())
        count = len(parsed[0])
        row = '| ' + ' | '.join([''] * count) + ' |'
        cursor = QTextCursor(after_block)
        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        cursor.insertText('\n' + row)
        self.set_table_cell_cursor(cursor.block(), table_cells(row)[0][0])

    def move_table_cell(self, backwards):
        block = self.textCursor().block()
        parsed = table_cells(block.text())
        if parsed is None:
            return False
        cells, _ = parsed
        offset = self.textCursor().positionInBlock()
        index = next((i for i, (_, end) in enumerate(cells) if offset <= end),
                     len(cells) - 1)
        target = index + (-1 if backwards else 1)
        if 0 <= target < len(cells):
            self.set_table_cell_cursor(block, cells[target])
            return True
        if backwards:
            other = block.previous()
            if other.userState() == 3:
                other = other.previous()
            if other.userState() not in (2, 4):
                return False
            self.set_table_cell_cursor(other, table_cells(other.text())[0][-1])
        else:
            other = block.next()
            if other.userState() == 3:
                other = other.next()
            if other.userState() == 4:
                self.set_table_cell_cursor(other, table_cells(other.text())[0][0])
            else:
                after = block.next() if block.userState() == 2 else block
                self.insert_table_row(after)
        return True

    def paintEvent(self, event):  # noqa: N802 (Qt API)
        super().paintEvent(event)
        highlighter = getattr(self, 'highlighter', None)
        if highlighter is None or not highlighter.enabled:
            return
        painter = QPainter(self.viewport())
        self.paint_code_panels(painter, event.rect())
        self.paint_tables(painter, event.rect())
        painter.setPen(QColor(highlighter.theme['md_rule']))
        inset = self.document().documentMargin()
        rule_right = self.viewport().width() - inset
        active_block = highlighter.active_block
        block = self.cursorForPosition(event.rect().topLeft()).block()
        while block.isValid():
            cursor = QTextCursor(block)
            rect = self.cursorRect(cursor)
            if rect.top() > event.rect().bottom():
                break
            if (block != active_block and block.userState() != 1
                    and re.fullmatch(r" {0,3}(?:(?:\*\s*){3,}|(?:-\s*){3,}|(?:_\s*){3,})", block.text())):
                y = rect.center().y()
                painter.drawLine(int(rect.left()), y, int(rule_right), y)
            block = block.next()
        painter.setPen(Qt.PenStyle.NoPen)
        list_color = QColor(highlighter.theme['md_list'])
        painter.setBrush(list_color)
        block = self.cursorForPosition(event.rect().topLeft()).block()
        while block.isValid():
            cursor = QTextCursor(block)
            start = self.cursorRect(cursor)
            if start.top() > event.rect().bottom():
                break
            line = block.text()
            bullet = re.match(r"^[-*+] ", line)
            numbered = re.match(r"^(\d+)[.)] ", line)
            if (block != active_block and block.userState() != 1
                    and (numbered or (bullet and not re.match(
                        r"^\s*(?:[-*_]\s*){3,}$", line)))):
                marker = numbered or bullet
                cursor.setPosition(block.position() + marker.end())
                end = self.cursorRect(cursor)
                marker_area = QRectF(start.left(), start.top(),
                                     end.left() - start.left(), start.height())
                if numbered:
                    painter.setPen(list_color)
                    marker_area.setRight(marker_area.right() - 4)
                    painter.drawText(marker_area, Qt.AlignmentFlag.AlignRight |
                                     Qt.AlignmentFlag.AlignVCenter, numbered.group(1) + '.')
                else:
                    painter.setPen(Qt.PenStyle.NoPen)
                    radius = max(3.0, self.fontMetrics().height() * 0.19)
                    painter.drawEllipse(marker_area.center(), radius, radius)
            block = block.next()
        painter.end()

    def paint_tables(self, painter, dirty):
        theme = self.highlighter.theme
        document = self.document()
        editing = self._table_edit_position
        left_margin = document.documentMargin()
        for delimiter_position, alignment, rows in self.table_regions:
            delimiter = document.findBlock(delimiter_position)
            if editing == delimiter_position or not rows:
                continue
            first = document.findBlock(rows[0][0])
            left = self.cursorRect(QTextCursor(first)).left()
            available = max(1, self.viewport().width() - left - left_margin)
            count = len(alignment)
            natural = [max(64.0, max((docs[i].idealWidth() + 24
                                      for _, docs in rows if i < len(docs)), default=64.0))
                       for i in range(count)]
            total = sum(natural)
            if total <= available:
                widths = [width + (available - total) / count for width in natural]
            else:
                widths = [available * width / total for width in natural]
            boundaries = [left]
            for width in widths:
                boundaries.append(boundaries[-1] + width)
            for row_index, (position, docs) in enumerate(rows):
                block = document.findBlock(position)
                top = self.cursorRect(QTextCursor(block)).top()
                if row_index + 1 < len(rows):
                    bottom = self.cursorRect(QTextCursor(
                        document.findBlock(rows[row_index + 1][0]))).top()
                else:
                    last = QTextCursor(block)
                    last.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    bottom = self.cursorRect(last).bottom() + 7
                row_rect = QRectF(left, top, available, bottom - top)
                if not row_rect.intersects(QRectF(dirty)):
                    continue
                if position != editing:
                    shade = theme['elevated'] if row_index == 0 or row_index % 2 == 0 else theme['editor']
                    painter.fillRect(row_rect, QColor(shade))
                painter.setPen(QColor(theme['border']))
                painter.drawRect(row_rect)
                for column in range(1, count):
                    painter.drawLine(int(boundaries[column]), int(top),
                                     int(boundaries[column]), int(bottom))
                if position == editing:
                    continue
                for column, doc in enumerate(docs[:count]):
                    width = max(1, widths[column] - 16)
                    doc.setTextWidth(width)
                    content = QTextCursor(doc)
                    content.select(QTextCursor.SelectionType.Document)
                    paragraph = content.blockFormat()
                    paragraph.setAlignment({'left': Qt.AlignmentFlag.AlignLeft,
                                            'center': Qt.AlignmentFlag.AlignHCenter,
                                            'right': Qt.AlignmentFlag.AlignRight}[alignment[column]])
                    content.mergeBlockFormat(paragraph)
                    painter.save()
                    cell = QRectF(boundaries[column] + 8, top, width, bottom - top)
                    painter.setClipRect(cell)
                    scale = min(1.0, max(0.1, (cell.height() - 2) / doc.size().height()))
                    offset = (cell.width() * (1 - scale) *
                              (1 if alignment[column] == 'right' else
                               0.5 if alignment[column] == 'center' else 0))
                    painter.translate(cell.left() + offset,
                                      cell.top() + (cell.height() - doc.size().height() * scale) / 2)
                    painter.scale(scale, scale)
                    doc.drawContents(painter, QRectF(0, 0, width, doc.size().height()))
                    painter.restore()

    def code_panel_rect(self, start_position, end_position):
        document = self.document()
        first = QTextCursor(document.findBlock(start_position))
        last = QTextCursor(document.findBlock(end_position))
        last.movePosition(QTextCursor.MoveOperation.EndOfBlock)
        top = self.cursorRect(first).top()
        bottom = self.cursorRect(last).bottom() + 1
        return QRectF(0, top, self.viewport().width(), bottom - top)

    def code_copy_rect(self, panel):
        return QRectF(panel.right() - 42, panel.top() + 10, 30, 30)

    def code_panel_at(self, position):
        if getattr(self, 'highlighter', None) is None or not self.highlighter.enabled:
            return None
        return next(((start, end) for start, end in self.code_panels
                     if self.code_panel_rect(start, end).contains(position)), None)

    def event(self, event):
        # Page margins belong to the scroll area's frame, so Qt doesn't route
        # their wheel events through the viewport's wheelEvent handler.
        if event.type() == QEvent.Type.Wheel:
            self.wheelEvent(event)
            return True
        return super().event(event)

    def wheelEvent(self, event):  # noqa: N802 (Qt API)
        # Some trackpads deliver pixel movement without an angle delta, which
        # QTextEdit ignores. Scroll the viewport directly for those events.
        pixels = event.pixelDelta()
        if not pixels.isNull():
            if pixels.y():
                bar = self.verticalScrollBar()
                bar.setValue(bar.value() - pixels.y())
            if pixels.x():
                bar = self.horizontalScrollBar()
                bar.setValue(bar.value() - pixels.x())
            event.accept()
            return
        super().wheelEvent(event)

    def mouseMoveEvent(self, event):  # noqa: N802 (Qt API)
        super().mouseMoveEvent(event)
        hovered = self.code_panel_at(event.position())
        if hovered != self._hovered_code_panel:
            self._hovered_code_panel = hovered
            self.viewport().update()
        over_copy = (hovered is not None and self.code_copy_rect(
            self.code_panel_rect(*hovered)).contains(event.position()))
        over_link = not over_copy and self.web_link_at_position(event.position()) is not None
        if over_link != self._hovered_link:
            if over_link:
                QApplication.setOverrideCursor(Qt.CursorShape.PointingHandCursor)
            else:
                QApplication.restoreOverrideCursor()
            self._hovered_link = over_link
        if over_copy:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            self.viewport().setToolTip("Copy code")
        elif over_link:
            self.viewport().setToolTip("Open link")
        else:
            self.viewport().unsetCursor()
            self.viewport().setToolTip("")

    def web_link_at_position(self, position):
        cursor = self.cursorForPosition(position.toPoint())
        block = cursor.block()
        if not block.isValid():
            return None
        highlighter = getattr(self, 'highlighter', None)
        markdown = highlighter is not None and highlighter.enabled
        if markdown and block.userState() == 1:
            return None
        offset = cursor.positionInBlock()
        if offset and self.cursorRect(cursor).left() > position.x():
            offset -= 1
        # QTextCursor offsets use UTF-16 units; Python strings use code points.
        text = block.text()
        offset = len(text.encode('utf-16-le')[:offset * 2].decode('utf-16-le', errors='ignore'))
        return web_link_at(text, offset, markdown)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt API)
        if (watched is self.viewport()
                and event.type() in (QEvent.Type.Leave, QEvent.Type.Hide)):
            if self._hovered_link:
                QApplication.restoreOverrideCursor()
                self._hovered_link = False
            if self._hovered_code_panel is not None:
                self._hovered_code_panel = None
                self.viewport().update()
            self.viewport().unsetCursor()
            self.viewport().setToolTip("")
        return super().eventFilter(watched, event)

    def dismiss_cursor(self):
        """Leave the Markdown source line as well as dismissing the caret."""
        self._cursor_dismissed = True
        cursor = self.textCursor()
        if cursor.hasSelection():
            cursor.clearSelection()
            self.setTextCursor(cursor)
        highlighter = getattr(self, 'highlighter', None)
        if highlighter is not None:
            highlighter.update_active_block()
        self.clearFocus()
        self.viewport().update()

    def focusInEvent(self, event):  # noqa: N802 (Qt API)
        super().focusInEvent(event)
        if self._cursor_dismissed:
            self._cursor_dismissed = False
            highlighter = getattr(self, 'highlighter', None)
            if highlighter is not None:
                highlighter.update_active_block()

    def mousePressEvent(self, event):  # noqa: N802 (Qt API)
        self._copy_pressed_panel = None
        self._pressed_link = None
        if (event.button() == Qt.MouseButton.LeftButton
                and getattr(self, 'highlighter', None) is not None
                and self.highlighter.enabled):
            panel = self.code_panel_at(event.position())
            if panel and self.code_copy_rect(self.code_panel_rect(*panel)).contains(event.position()):
                self._hovered_code_panel = panel
                self._copy_pressed_panel = panel
                self.viewport().update()
                event.accept()
                return
        if (event.button() == Qt.MouseButton.LeftButton
                and event.modifiers() == Qt.KeyboardModifier.NoModifier):
            url = self.web_link_at_position(event.position())
            if url:
                self._pressed_link = (url, event.position())
        super().mousePressEvent(event)
        block = self.textCursor().block()
        if block.userState() in (2, 3, 4):
            self._table_edit_position = block.position()
            self.highlighter.rehighlightBlock(block)
            self.viewport().update()

    def mouseReleaseEvent(self, event):  # noqa: N802 (Qt API)
        panel = self._copy_pressed_panel
        self._copy_pressed_panel = None
        pressed_link = self._pressed_link
        self._pressed_link = None
        if panel is not None and event.button() == Qt.MouseButton.LeftButton:
            start, end = panel
            if self.code_copy_rect(self.code_panel_rect(start, end)).contains(event.position()):
                block = self.document().findBlock(start).next()
                lines = []
                while block.isValid() and block.position() <= end:
                    if block.position() == end and re.match(
                            r"^\s*(?:`{3,}|~{3,})", block.text()):
                        break
                    lines.append(block.text())
                    block = block.next()
                clipboard = QApplication.clipboard()
                copied = '\n'.join(lines)
                clipboard.setText(copied, QClipboard.Mode.Clipboard)
                if clipboard.supportsSelection():
                    clipboard.setText(copied, QClipboard.Mode.Selection)
                self.viewport().setToolTip("")
                QToolTip.showText(event.globalPosition().toPoint(), "Copied",
                                  self.viewport(), self.code_copy_rect(
                                      self.code_panel_rect(start, end)).toRect(), 1500)
            event.accept()
            return
        if (pressed_link is not None and event.button() == Qt.MouseButton.LeftButton
                and (event.position() - pressed_link[1]).manhattanLength()
                < QApplication.startDragDistance() and not self.textCursor().hasSelection()):
            QDesktopServices.openUrl(QUrl(pressed_link[0]))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def paint_code_panels(self, painter, dirty):
        highlighter = self.highlighter
        panel_color = QColor(highlighter.theme['md_code_background'])
        base_color = QColor(highlighter.theme['editor'])
        icon_color = highlighter.theme['secondary']
        for start, end in self.code_panels:
            panel = self.code_panel_rect(start, end)
            if not panel.intersects(QRectF(dirty)):
                continue
            inset = self.document().documentMargin()
            painter.fillRect(QRectF(panel.left(), panel.top(), inset, panel.height()), panel_color)
            painter.fillRect(QRectF(panel.right() - inset, panel.top(),
                                    inset, panel.height()), panel_color)
            block = self.document().findBlock(start)
            if panel.top() < dirty.top():
                visible = self.cursorForPosition(dirty.topLeft()).block()
                if visible.position() > block.position():
                    block = visible.previous()
            while block.isValid() and block.position() < end:
                next_block = block.next()
                cursor = QTextCursor(block)
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                gap_top = self.cursorRect(cursor).bottom() + 1
                gap_bottom = self.cursorRect(QTextCursor(next_block)).top()
                if gap_top > dirty.bottom():
                    break
                if gap_bottom > gap_top:
                    painter.fillRect(QRectF(panel.left(), gap_top,
                                            panel.width(), gap_bottom - gap_top), panel_color)
                block = next_block
            corners = QPainterPath()
            corners.setFillRule(Qt.FillRule.OddEvenFill)
            corners.addRect(panel)
            corners.addRoundedRect(panel, 8, 8)
            painter.fillPath(corners, base_color)
            if (start, end) == self._hovered_code_panel:
                icon = self.code_copy_rect(panel)
                boxicon("copy", icon_color).render(
                    painter, QRectF(icon.left() + 3, icon.top() + 2, 24, 24))

    def set_max_page_width(self, pixels: int):
        self.max_page_width = pixels
        self.update_page_margins()

    def contextMenuEvent(self, event):  # noqa: N802
        if not hasattr(self, 'spelling'):
            return super().contextMenuEvent(event)
        menu = self.spelling.context_menu(event.pos())
        menu.exec(event.globalPos())
        menu.deleteLater()

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self.update_page_margins()
        self.update_scroll_range()
        self.schedule_code_panel_update(full=True)

    def update_page_margins(self):
        margins = self.viewportMargins()
        available = self.viewport().width() + margins.left() + margins.right()
        extra = max(0, available - 52 - self.max_page_width) if self.max_page_width else 0
        left, right = 26 + extra // 2, 26 + (extra + 1) // 2
        if margins.left() != left or margins.right() != right:
            self.setViewportMargins(left, 10, right, 10)

    def set_paragraph_spacing(self, pixels: int):
        self.paragraph_spacing = pixels
        cursor = self.textCursor()
        formatting_cursor = QTextCursor(self.document())
        formatting_cursor.select(QTextCursor.SelectionType.Document)
        block_format = QTextBlockFormat()
        block_format.setBottomMargin(pixels)
        was_modified = self.document().isModified()
        # Block formatting reports a contentsChange range too, but changes only
        # presentation. Keep source consumers (headings, spelling, find) idle.
        self._formatting_document = True
        try:
            formatting_cursor.mergeBlockFormat(block_format)
        finally:
            self._formatting_document = False
        self.document().setModified(was_modified)
        self.setTextCursor(cursor)
        self.schedule_code_panel_update(full=True)

    def canInsertFromMimeData(self, source):  # noqa: N802
        return super().canInsertFromMimeData(source)

    def insertFromMimeData(self, source):  # noqa: N802
        super().insertFromMimeData(source)
        # Qt can give pasted blocks a fresh format instead of inheriting the
        # document's paragraph margin, especially at the end of the note.
        self.set_paragraph_spacing(self.paragraph_spacing)



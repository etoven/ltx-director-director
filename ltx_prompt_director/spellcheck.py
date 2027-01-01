"""Inline spell checking for Qt text boxes using installed system dictionaries."""
from __future__ import annotations

from .menu_strings import MENU_TEXT, DYNAMIC
import re
from functools import lru_cache

from PySide6.QtCore import QLocale, QSignalBlocker, Qt
from PySide6.QtGui import QAction, QColor, QFont, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QTextEdit
from .inline_cues import NOTE_TAG
from .prompt_timecodes import timecodes, utf16_length

try:
    import enchant
except (ImportError, OSError):
    enchant = None


WORDS = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
DIRECTIVES = re.compile(r'(?<!\w)/(?:refine-global|refine|keep|avoid|focus)\b', re.IGNORECASE)


@lru_cache(maxsize=1)
def system_dictionary():
    if enchant is None:
        return None
    try:
        locale = QLocale.system().name()
        candidates = (locale, locale.split('_')[0]) if locale not in ('C', 'POSIX') else ('en_US',)
        return next((enchant.Dict(tag) for tag in candidates if enchant.dict_exists(tag)), None)
    except (enchant.Error, OSError):
        return None


class SpellHighlighter(QSyntaxHighlighter):
    def __init__(self, editor: QTextEdit, dictionary):
        super().__init__(editor.document())
        # Review projections replace documents. The checker and its session
        # dictionary belong to the editor, not a potentially discarded draft.
        self.setParent(editor)
        self.editor = editor
        self.dictionary = dictionary
        self._known: dict[str, bool] = {}
        self._format = QTextCharFormat()
        self._format.setUnderlineStyle(QTextCharFormat.UnderlineStyle.SpellCheckUnderline)
        self._format.setUnderlineColor(QColor('#e98686'))

    def misspelled(self, word: str) -> bool:
        if self.dictionary is None or len(word) < 3 or word.isupper():
            return False
        key = word.casefold()
        if key not in self._known:
            self._known[key] = not self.dictionary.check(word)
        return self._known[key]

    def highlightBlock(self, text: str) -> None:
        from .markdown_editor import MarkdownEdit
        if isinstance(self.editor, MarkdownEdit):
            for match in re.finditer(r'^#{1,6} .+$|\*\*[^*]+\*\*|(?<!\*)\*[^*]+\*(?!\*)', text):
                style = QTextCharFormat()
                if match.group().startswith(('#', '**')):
                    style.setFontWeight(700)
                else:
                    style.setFontItalic(True)
                if match.group().startswith('#'):
                    style.setForeground(QColor('#9ad8e0'))
                self.setFormat(utf16_length(text[:match.start()]), utf16_length(match.group()), style)
        for match in WORDS.finditer(text):
            if not any(tag.start() <= match.start() < tag.end() for tag in DIRECTIVES.finditer(text)) and self.misspelled(match.group()):
                self.setFormat(utf16_length(text[:match.start()]), utf16_length(match.group()), self._format)
        pill = QTextCharFormat()
        pill.setForeground(QColor('#d0f3ff'))
        pill.setBackground(QColor('#245163'))
        pill.setFontWeight(700)
        for match in DIRECTIVES.finditer(text):
            self.setFormat(utf16_length(text[:match.start()]), utf16_length(match.group()), pill)
        if getattr(self.editor, 'highlight_timeline_timecodes', False):
            timing = QTextCharFormat()
            timing.setForeground(QColor('#d0f3ff'))
            timing.setBackground(QColor('#245163'))
            timing.setFontWeight(700)
            for match in timecodes(text):
                self.setFormat(utf16_length(text[:match.start()]), len(match.group()), timing)

        reference_links = getattr(self.editor, 'highlight_reference_links', None)
        if reference_links and reference_links():
            from .subject_tooltips import LINK, reference_colors
            link = QTextCharFormat()
            link.setFontPointSize(max(8, self.editor.fontInfo().pointSizeF() * .92))
            leading = QTextCharFormat(link)
            leading.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
            leading.setFontLetterSpacing(self.editor.fontMetrics().height() * .78)
            for match in LINK.finditer(text):
                foreground, background = reference_colors(match[0])
                for style in (link, leading):
                    style.setForeground(QColor(foreground))
                    style.setBackground(QColor(background))
                start = utf16_length(text[:match.start()])
                count = utf16_length(match.group())
                leading.setForeground(QColor(0, 0, 0, 0))
                self.setFormat(start, 1, leading)
                self.setFormat(start + 1, count - 1, link)

    def accept(self, word: str) -> None:
        self.dictionary.add_to_session(word)
        self._known.clear()
        self.rehighlight()


def refresh_spellcheck(editor: QTextEdit) -> None:
    """Restore spelling after document swaps or review-format normalization."""
    highlighter = getattr(editor, '_spell_highlighter', None)
    if highlighter is None:
        return
    with QSignalBlocker(editor):
        if highlighter.document() is not editor.document():
            highlighter.setDocument(editor.document())
        highlighter.rehighlight()


def install_spellcheck(editor: QTextEdit) -> SpellHighlighter | None:
    """Decorate an existing text box; preserve Qt editing and the plain text."""
    if getattr(editor, '_spell_highlighter', None):
        refresh_spellcheck(editor)
        return editor._spell_highlighter
    dictionary = system_dictionary()
    highlighter = SpellHighlighter(editor, dictionary)
    editor._spell_highlighter = highlighter
    editor.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def menu_at(point):
        menu = spellcheck_menu(editor, point, highlighter)
        menu.exec(editor.viewport().mapToGlobal(point))
        menu.deleteLater()

    editor.customContextMenuRequested.connect(menu_at)
    return highlighter


def spellcheck_menu(editor: QTextEdit, point, highlighter: SpellHighlighter):
    """Build a standard editor menu with inline suggestions before editing actions."""
    cursor = editor.cursorForPosition(point)
    cursor.select(QTextCursor.SelectionType.WordUnderCursor)
    word = cursor.selectedText().strip()
    menu = editor.createStandardContextMenu(point)
    note = editor.cursorForPosition(point).currentTable()
    if note and note.format().property(NOTE_TAG):
        anchor = menu.actions()[0] if menu.actions() else None
        removal = QAction(MENU_TEXT['application_remove_inline_note'], menu)
        if anchor:
            menu.insertAction(anchor, removal)
            menu.insertSeparator(anchor)
        else:
            menu.addAction(removal)
            menu.addSeparator()
        removal.triggered.connect(lambda checked=False, table=note: table.removeRows(0, table.rows()))
    if highlighter.dictionary and WORDS.fullmatch(word) and highlighter.misspelled(word):
        anchor = menu.actions()[0] if menu.actions() else None
        for replacement in highlighter.dictionary.suggest(word)[:7]:
            action = QAction(replacement, menu)
            if anchor:
                menu.insertAction(anchor, action)
            else:
                menu.addAction(action)
            action.triggered.connect(lambda checked=False, value=replacement, selected=QTextCursor(cursor): _replace(editor, selected, value))
        ignore = QAction(DYNAMIC['ignore'].format(word=word), menu)
        if anchor:
            menu.insertAction(anchor, ignore)
            menu.insertSeparator(anchor)
        else:
            menu.addAction(ignore)
            menu.addSeparator()
        ignore.triggered.connect(lambda checked=False, value=word: highlighter.accept(value))
    return menu


def _replace(editor: QTextEdit, cursor: QTextCursor, replacement: str) -> None:
    if hasattr(editor, 'replace_cursor'):
        editor.replace_cursor(cursor, replacement)
        return
    cursor.insertText(replacement)
    editor.setTextCursor(cursor)

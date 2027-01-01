"""Polished live AI summaries and progressive parsed-JSON generation previews."""
from __future__ import annotations

from importlib.resources import files

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QDockWidget, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSizePolicy, QSplitter, QTabWidget, QTextEdit, QVBoxLayout, QWidget,
)

from .stream_json import structured_stream_html

REASONING_HELP = (
    "Waiting for provider-published reasoning summaries…\n"
    "Some models only stream generated text. Internal reasoning is not exposed."
)
OUTPUT_HELP = "Waiting for the first structured field…"


class LiveOutputPane(QFrame):
    """Display provider-published summaries and decoded output, without applying it."""

    def __init__(self, parent=None, *, collapsible=True):
        super().__init__(parent)
        self.setObjectName("liveOutputPanel")
        self.setStyleSheet(
            "#liveOutputPanel{background:#111c2b;border:1px solid #385b88;border-radius:8px}"
            "QPlainTextEdit,QTextEdit{background:#0a1420;color:#e2ecfa;border:1px solid #263a52;"
            "border-radius:5px;padding:6px;font-family:monospace}"
            "QLabel{color:#cddbeb}"
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.received_reasoning = False
        self.raw_output = ""
        self._complete = False
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(65)
        self._render_timer.timeout.connect(self._render_output)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 9)
        layout.setSpacing(6)
        header = QHBoxLayout()
        self.title = QLabel("✦ Live AI Activity")
        self.title.setStyleSheet("font-weight:600")
        header.addWidget(self.title)
        self.status = QLabel("Ready")
        header.addWidget(self.status)
        header.addStretch()
        self.auto_scroll = QCheckBox("Auto-scroll")
        self.auto_scroll.setChecked(True)
        header.addWidget(self.auto_scroll)
        self.toggle = QPushButton("▴ Hide" if collapsible else "")
        self.toggle.setFixedWidth(70)
        self.toggle.setVisible(collapsible)
        self.toggle.clicked.connect(self.toggle_content)
        header.addWidget(self.toggle)
        layout.addLayout(header)
        self.content = QWidget()
        body = QHBoxLayout(self.content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(4)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        self.reasoning, reasoning_section = self._make_column(
            "Reasoning summary", REASONING_HELP, "ai-reasoning", reasoning=True,
        )
        self.output, output_section = self._make_column(
            "Generated prompt · parsed live", OUTPUT_HELP, "ai-prompt", reasoning=False,
        )
        self.splitter.addWidget(reasoning_section)
        self.splitter.addWidget(output_section)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        body.addWidget(self.splitter)
        layout.addWidget(self.content, 1)

    def _make_column(self, title: str, placeholder: str, symbol: str, *, reasoning: bool):
        column = QFrame()
        column.setFrameShape(QFrame.Shape.NoFrame)
        vertical = QVBoxLayout(column)
        vertical.setContentsMargins(0, 0, 0, 0)
        vertical.setSpacing(4)
        heading = QHBoxLayout()
        image = QLabel()
        asset = files("ltx_prompt_director").joinpath(f"assets/{symbol}.svg")
        image.setPixmap(QIcon(str(asset)).pixmap(17, 17))
        heading.addWidget(image)
        label = QLabel(title)
        label.setStyleSheet("font-weight:600;color:#9bc8ff")
        heading.addWidget(label)
        heading.addStretch()
        vertical.addLayout(heading)
        view = QPlainTextEdit() if reasoning else QTextEdit()
        view.setReadOnly(True)
        if not reasoning:
            view.setAcceptRichText(True)
        view.setPlaceholderText(placeholder)
        view.setMinimumHeight(80)
        vertical.addWidget(view, 1)
        return view, column

    def toggle_content(self):
        visible = not self.content.isVisible()
        self.content.setVisible(visible)
        self.toggle.setText("▴ Hide" if visible else "▾ Show")

    def begin(self, activity: str, model: str):
        self._render_timer.stop()
        self.raw_output = ""
        self._complete = False
        self.received_reasoning = False
        self.reasoning.clear()
        self.output.clear()
        self.reasoning.setPlaceholderText(REASONING_HELP)
        self.output.setPlaceholderText(OUTPUT_HELP)
        self.status.setText(f"{model} · {activity}")
        if not self.content.isVisible():
            self.content.show()
            self.toggle.setText("▴ Hide")
        self.show()

    def receive_stream(self, kind: str, text: str):
        if kind == "reset":
            self._render_timer.stop()
            self.raw_output = ""
            self._complete = False
            self.reasoning.clear()
            self.output.clear()
            self.received_reasoning = False
            self.status.setText(text or "Retrying…")
        elif kind == "reasoning":
            self.received_reasoning = True
            self._append_reasoning(text)
        elif kind == "output":
            self.raw_output += text
            if not self._render_timer.isActive():
                self._render_timer.start()
        elif kind == "status":
            self.status.setText(text)

    def _append_reasoning(self, value: str):
        if not value:
            return
        scroll = self.reasoning.verticalScrollBar()
        previous = scroll.value()
        cursor = self.reasoning.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(value)
        if self.auto_scroll.isChecked():
            self.reasoning.setTextCursor(cursor)
            scroll.setValue(scroll.maximum())
        else:
            scroll.setValue(previous)

    def _render_output(self):
        scroll = self.output.verticalScrollBar()
        at = scroll.value()
        self.output.setHtml(structured_stream_html(self.raw_output, complete=self._complete))
        if self.auto_scroll.isChecked():
            scroll.setValue(scroll.maximum())
        else:
            scroll.setValue(at)

    def finish(self, success: bool):
        self._render_timer.stop()
        self._complete = success
        self._render_output()
        self.status.setText("Complete" if success else "Generation failed")
        if not self.received_reasoning:
            self.reasoning.setPlaceholderText("This model did not publish a reasoning summary.")



class ReasoningActivityDock(QDockWidget):
    """Inspect writing and image requests without overwriting concurrent activity."""

    def __init__(self, owner):
        super().__init__("AI ACTIVITY", owner)
        self.setObjectName("aiActivityDock")
        self.setAllowedAreas(
            Qt.DockWidgetArea.AllDockWidgetAreas
        )
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable |
            QDockWidget.DockWidgetFeature.DockWidgetMovable |
            QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setElideMode(Qt.ElideRight)
        bar = self.tabs.tabBar()
        bar.setAccessibleName('AI jobs')
        bar.setExpanding(False)
        bar.setObjectName('activityJobs')
        bar.setStyleSheet("""
            QTabBar#activityJobs::tab {background:#292929;color:#ccc;border:1px solid #474747;
                border-radius:4px;margin-right:3px;padding:3px 7px;font-size:12px;max-width:170px}
            QTabBar#activityJobs::tab:hover {background:#393939;color:white}
            QTabBar#activityJobs::tab:selected {background:#253851;border-color:#6ea8ff;color:white}
        """)
        self.images = {}
        self.last_result = None
        self.idle = ActivityPage(self)
        self.tabs.addTab(self.idle, 'Idle')
        self.tabs.setTabBarAutoHide(True)
        self.tabs.setAttribute(Qt.WA_StyledBackground)
        self.tabs.setStyleSheet("QTabWidget {background:#202020} QTabWidget::pane {border:0}")
        self.setWidget(self.tabs)
        self.resize(420, 320)
        self.hide()

    def begin(self, activity, model, *, title=None):
        page = ActivityPage(self)
        page.title = title or activity or "Writing"
        page.model = model
        page.model_status.setText(activity)
        page.stats.setText(model)
        if self.tabs.indexOf(self.idle) >= 0:
            self.tabs.removeTab(self.tabs.indexOf(self.idle))
        if self.last_result is not None:
            self._remove(self.last_result)
            self.last_result = None
        index = self.tabs.addTab(page, page.title.replace('&', '&&'))
        self.tabs.setTabToolTip(index, f'{page.title} · {model}')
        return page

    def _remove(self, page):
        self.tabs.removeTab(self.tabs.indexOf(page))
        page.deleteLater()

    def completed_page(self, page, status):
        if page is self.last_result or self.tabs.indexOf(page) < 0:
            return
        page.model_status.setText(status)
        if self.tabs.count() > 1:
            self._remove(page)
        else:
            self.last_result = page

    def clear_page(self, page):
        if page is self.last_result:
            self._remove(page)
            self.last_result = None
            self.tabs.addTab(self.idle, 'Idle')
        elif page is not self.idle:
            page.inputs.populate([])
            page.reasoning.clear()
            page.changes.clear()

    def image_event(self, job, event):
        if job.kind != 'Image':
            return
        kind = event.get('kind')
        page = self.images.get(job.id)
        if page is None:
            if kind not in ('started', 'artwork_inputs') or job.state in ('Complete', 'Cancelled', 'Failed'):
                return
            destination = (job.remote_target or {}).get('name') or job.source.title()
            model = {'h3_image': 'MiniMax H3-Image', 'flux2': 'Flux 2 Klein', 'pony': 'Pony'}.get(job.model, job.model)
            page = self.begin(job.title or 'Image', f'{model} · {destination}')
            self.images[job.id] = page
            page.model_status.setText('Generating image…')
            page.prompt_heading.setText('✦  Submitted image prompt')
            page.detail_heading.setText('▤  Generation details')
            page.reasoning.setPlaceholderText('Waiting for the image prompt…')
            page.changes.setPlaceholderText('Waiting for generation details…')
        if job.state in ('Complete', 'Failed', 'Cancelled'):
            del self.images[job.id]
            if job.error or job.output_path:
                page.changes.appendPlainText('\n' + (job.error or job.output_path))
            self.completed_page(page, job.state)
        elif kind == 'artwork_inputs':
            pictures = event['pictures']
            count = '1 picture' if len(pictures) == 1 else f'{len(pictures)} pictures'
            page.stats.setText(f"{job.title}\n{page.model} · {event['details']} · {count}")
            prompt = event['prompt']
            page.inputs.populate([*pictures, ('User instructions', f'{len(prompt.split()):,} words', prompt, None, None)])
            page.reasoning.setPlainText(prompt)
            page.changes.setPlainText('\n\n'.join([event['details'], *(r[2] for r in pictures)]))
        elif kind == 'progress':
            step, count = event.get('step'), event.get('sampling_steps')
            message = event.get('message') or 'Generating image…'
            if step and count and f'{step}/{count}' not in message:
                message = f'{step}/{count} · {message}'
            page.model_status.setText(message)
            self.tabs.setTabToolTip(self.tabs.indexOf(page), f'{page.title} · {page.model}\n{message}')


class ActivityPage(QWidget):
    """The shared activity layout, with independent content and scroll state per job."""

    def __init__(self, owner):
        super().__init__()
        self.dock = owner
        from .instruction_design import STYLE, label
        panel = self
        panel.setAttribute(Qt.WA_StyledBackground)
        panel.setObjectName('activitySurface')
        panel.setStyleSheet(STYLE)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 8, 10, 8)
        header = QHBoxLayout()
        header.addWidget(label("✦  Model Activity"))
        self.model_status = QLabel("Idle")
        self.model_status.setTextFormat(Qt.PlainText)
        header.addWidget(self.model_status)
        header.addStretch()
        self.model_status.setStyleSheet('color:#51e2c0;background:#133539;border-radius:8px;padding:4px')
        self.model_status.setMaximumWidth(245)
        self.model_status.setWordWrap(True)
        clear = QPushButton('Clear panel')
        clear.clicked.connect(lambda: owner.clear_page(self))
        header.addWidget(clear)
        layout.addLayout(header)
        from .activity_inputs import InputStrip
        self.stats = label('', 'muted')
        self.stats.setTextFormat(Qt.PlainText)
        self.before = ''
        self.surface = ("unified", 0)
        self.stats.setWordWrap(True)
        layout.addWidget(self.stats)
        self.inputs = InputStrip()
        layout.addWidget(self.inputs)
        self.reasoning = QPlainTextEdit()
        self.reasoning.setReadOnly(True)
        self.reasoning.setPlaceholderText(REASONING_HELP)
        self.reasoning.setStyleSheet('background:#202020;border:0;color:#e3e3e3;font-size:15px;padding:9px')
        self._reply = []
        toggle = QPushButton('Collapse →')
        toggle.setCheckable(True)
        header.addWidget(toggle)
        side = QWidget()
        toggle.toggled.connect(side.setHidden)
        toggle.toggled.connect(lambda hidden: toggle.setText('← Summary' if hidden else 'Collapse →'))
        right = QVBoxLayout(side)
        right.setContentsMargins(0, 0, 0, 0)
        self.changes = QPlainTextEdit()
        self.changes.setReadOnly(True)
        self.changes.setStyleSheet('background:#202020;border:1px solid #474747;border-radius:6px;color:#e3e3e3;padding:8px')
        self.changes.setPlaceholderText('Changes appear when generation finishes.')
        self.detail_heading = label('▤  Generated Change Summary', 'accent')
        right.addWidget(self.detail_heading)
        right.addWidget(self.changes)
        thinking = QWidget()
        left = QVBoxLayout(thinking)
        left.setContentsMargins(0, 0, 0, 0)
        self.prompt_heading = label('✦  Model Thinking', 'accent')
        left.addWidget(self.prompt_heading)
        left.addWidget(self.reasoning)
        split = QSplitter(Qt.Horizontal)
        split.addWidget(thinking)
        split.addWidget(side)
        split.setSizes([620, 305])
        split.setStretchFactor(0, 2)
        layout.addWidget(split, 1)

    def _reset_stream(self):
        self._reply.clear()
        self.reasoning.clear()
        self.reasoning.setPlaceholderText(REASONING_HELP)
        self.changes.clear()

    def receive_stream(self, kind: str, text: object):
        if kind == 'inputs':
            self._reset_stream()
            self.inputs.populate(text)
            self.stats.setText(f'{self.model} · {len(text)} inputs')
        elif kind == 'usage':
            self.stats.setText(f'{self.model} · {self.inputs.count()} inputs · {text} input tokens')
        elif kind == 'output':
            self._reply.append(text)
        elif kind == 'reset':
            self._reset_stream()
            self.model_status.setText(text or 'Retrying…')
        elif kind == 'status':
            self.model_status.setText(text)
        elif kind == 'reasoning' and text:
            stream = self.reasoning
            bar = stream.verticalScrollBar()
            follow = bar.maximum() - bar.value() <= 4
            cursor = QTextCursor(stream.document())
            cursor.movePosition(QTextCursor.End)
            cursor.insertText(text)
            if follow:
                bar.setValue(bar.maximum())

    def finish(self, success: bool):
        self.dock.completed_page(self, "Complete" if success else "Generation failed")
        if self.reasoning.document().isEmpty():
            self.reasoning.setPlaceholderText("No thinking summary was shared by this provider.")
        if not success:
            return
        from .stream_json import live_fields
        raw = ''.join(self._reply)
        fields = [(k, v) for k, v, _ in live_fields(raw) if v.strip()]
        after = '\n'.join(value for _, value in fields) or raw
        if not after:
            return
        from .ai_inline_diff import select_streamed_text, word_diff
        candidate = select_streamed_text(raw, *self.surface) or after
        lines = []
        for key, value in fields[:12]:
            count = len(value.split())
            detail = value if key.lower() == 'duration' else f"{count} {'word' if count == 1 else 'words'}"
            lines.append(f'• {key} · {detail}')
        if self.before:
            edits = [(op, text.strip()) for op, text in word_diff(self.before, candidate)
                     if op != 'equal' and text.strip()]
            for op, value in edits[:10]:
                lines.append(('＋ Added   ' if op == 'added' else '− Removed   ') + value[:180])
            if len(edits) > 10:
                lines.append(f'{len(edits)-10} additional changes')
        lines.extend(['Before', self.before or 'Empty editor', 'Generated', candidate])
        self.changes.setPlainText('\n\n'.join(lines))

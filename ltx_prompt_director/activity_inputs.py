"""Transient, request-local previews. Only provider content and schema enter this view."""
from .director_controls import ActionButton
import base64
import json
import re

from PySide6.QtCore import Qt, QSize, QBuffer, QIODevice, QUrl
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QDialog, QLabel, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)
from .instruction_design import STYLE, label


def report_inputs(parts, schema):
    from .ai_stream import send_stream, streaming_enabled
    if not streaming_enabled():
        return
    records, texts = [], []
    for part in parts:
        if 'text' in part:
            texts.append(part['text'])
            continue
        inline = part.get('inline_data', {})
        mime, data = inline.get('mime_type', ''), inline.get('data', '')
        url = part.get('image_url', '')
        if url.startswith('data:'):
            header, _, data = url.partition(',')
            mime = header[5:].split(';')[0]
        if not data:
            continue
        try:
            raw = base64.b64decode(data)
        except ValueError:
            continue
        kind = mime.partition('/')[0].title()
        image = QImage()
        detail = f'{mime} · {len(raw)/1024:,.1f} KiB'
        if kind == 'Image':
            image = QImage.fromData(raw)
            detail += f' · {image.width()} × {image.height()}'
        elif kind in ('Audio', 'Video'):
            image, duration = sample_preview(raw, kind)
            if duration:
                detail = f'{mime} · {duration:.1f} s · {len(raw)/1024:,.1f} KiB'
        else:
            continue
        records.append((kind, detail, texts[-1] if texts else '', raw, image))
    body = '\n\n'.join(texts)
    contract = json.dumps(schema, ensure_ascii=False, indent=2)
    records.extend([('User instructions', f'{len(body.split()):,} words', body, None, None),
                    ('Output schema', 'JSON', contract, None, None)])
    send_stream('inputs', records)


def sample_preview(raw, kind):
    import io
    import av
    import numpy as np
    try:
        with av.open(io.BytesIO(raw), format=None, options={'protocol_whitelist':'pipe'}) as source:
            duration = (source.duration or 0) / av.time_base
            if kind == 'Video':
                frame = next(source.decode(video=0))
                array = frame.to_ndarray(format='rgb24')
                return QImage(array.data, frame.width, frame.height, array.strides[0], QImage.Format_RGB888).copy(), duration
            levels = []
            for frame in source.decode(audio=0):
                levels.append(float(np.abs(frame.to_ndarray().astype('float32')).max()))
                if len(levels) >= 4096:
                    break
            if levels:
                from PySide6.QtGui import QPainter, QColor
                wave = QImage(160, 54, QImage.Format_RGB32)
                wave.fill(QColor('#202020'))
                painter = QPainter(wave)
                painter.setPen(QColor('#bcbcbc'))
                for x in range(0, 160, 3):
                    height = max(1, round(24*levels[x*len(levels)//160]/max(1e-8,max(levels))))
                    painter.drawLine(x, 27-height, x, 27+height)
                painter.end()
                return wave, duration
    except Exception:
        pass
    return QImage(), 0


class InputStrip(QListWidget):
    def __init__(self):
        super().__init__()
        self.setFlow(self.Flow.LeftToRight)
        self.setWrapping(False)
        self.setFixedHeight(164)
        self.setSpacing(4)
        self.setStyleSheet('QListWidget{background:#202020;border:0} QListWidget::item{background:#292929;border:1px solid #474747;border-radius:8px} QListWidget::item:hover,QListWidget::item:selected{border-color:#6ea8ff;background:#393939}')
        self.itemClicked.connect(self.inspect)
        self.setHorizontalScrollMode(self.ScrollMode.ScrollPerPixel)
        self.records = []

    def populate(self, records):
        self.clear()
        self.records = records
        for kind, detail, text, raw, image in records:
            item = QListWidgetItem()
            item.setSizeHint(QSize(187, 134))
            item.setToolTip(text if kind == 'Image' and raw is None else detail)
            self.addItem(item)
            tile = QWidget()
            tile.setAttribute(Qt.WA_TransparentForMouseEvents)
            tile.setStyleSheet('background:transparent')
            box = QVBoxLayout(tile)
            box.setSpacing(3)
            symbols = {'Image':'▧', 'Audio':'♫', 'Video':'▣', 'User instructions':'▤', 'Output schema':'{ }'}
            heading = detail.split(' · ')[0] if kind == 'Image' and raw is None else kind
            box.addWidget(label(symbols[kind] + '   ' + heading, 'accent'))
            parts = detail.split(' · ')
            filename = re.search(r'[^/\\\n—]+?\.(?:png|jpg|jpeg|webp|mp4|wav|mov|mp3|ogg|m4a|webm)\b', text[-250:], re.I) if raw else None
            title = filename.group().strip() if filename else parts[0]
            if kind == 'Image' and raw is None:
                role = text.partition(' — ')[2].split(' — ')[0]
                title = self.fontMetrics().elidedText(role, Qt.ElideMiddle, 156)
            elif raw and len(parts) > 1:
                title = self.fontMetrics().elidedText(title, Qt.ElideMiddle, 91) + ' · ' + parts[1]
            meta = label(title, 'muted')
            meta.setTextFormat(Qt.PlainText)
            box.addWidget(meta)
            preview = QLabel()
            preview.setFixedSize(169, 65)
            preview.setTextFormat(Qt.PlainText)
            preview.setStyleSheet('background:#202020;border-radius:5px;color:#bcbcbc;font:10px monospace')
            if image and not image.isNull():
                preview.setAlignment(Qt.AlignCenter)
                preview.setPixmap(QPixmap.fromImage(image.scaled(169, 65, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)))
            else:
                preview.setWordWrap(True)
                preview.setText(text[:105] if not raw else '   ▶   Preview sample')
            if kind in ('Audio', 'Video'):
                play = QLabel(' ▶', preview)
                play.setGeometry(68, 16, 32, 32)
                play.setStyleSheet('background:#202020;color:white;border-radius:16px;font-size:18px')
            box.addWidget(preview)
            self.setItemWidget(item, tile)

    def inspect(self, item):
        kind, detail, text, raw, image = self.records[self.row(item)]
        dialog = QDialog(self)
        dialog.setWindowTitle('View content — ' + kind)
        dialog.setObjectName('contextInspector')
        dialog.setStyleSheet(STYLE)
        dialog.resize(680, 460)
        box = QVBoxLayout(dialog)
        box.setContentsMargins(24, 24, 24, 24)
        box.addWidget(label('View Content — ' + kind))
        info = QLabel(detail)
        info.setTextFormat(Qt.PlainText)
        box.addWidget(info)
        if kind == 'Image':
            picture = QLabel()
            picture.setAlignment(Qt.AlignCenter)
            picture.setPixmap(QPixmap.fromImage(image.scaled(650, 345, Qt.KeepAspectRatio, Qt.SmoothTransformation)))
            box.addWidget(picture)
            full = ActionButton('Full resolution  ·  Space')
            from .hotkey_bindings import shortcut
            full.setShortcut(shortcut("play"))
            def enlarge():
                from PySide6.QtWidgets import QScrollArea
                viewer = QDialog(dialog)
                viewer.setWindowTitle(detail)
                area = QScrollArea()
                original = QLabel()
                original.setPixmap(QPixmap.fromImage(image))
                area.setWidget(original)
                QVBoxLayout(viewer).addWidget(area)
                viewer.showFullScreen()
                viewer.exec()
            full.clicked.connect(enlarge)
            if raw is None:
                full.setText('Enlarge preview  ·  Space')
            box.addWidget(full)
        elif raw:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PySide6.QtMultimediaWidgets import QVideoWidget
            player = QMediaPlayer(dialog)
            audio = QAudioOutput(dialog)
            player.setAudioOutput(audio)
            if kind == 'Video':
                screen = QVideoWidget()
                box.addWidget(screen, 1)
                player.setVideoOutput(screen)
            buffer = QBuffer(dialog)
            buffer.setData(raw)
            buffer.open(QIODevice.ReadOnly)
            from PySide6.QtWidgets import QSlider
            seek = QSlider(Qt.Horizontal)
            seek.sliderMoved.connect(player.setPosition)
            player.positionChanged.connect(seek.setValue)
            player.durationChanged.connect(lambda value: seek.setRange(0, value))
            box.addWidget(seek)
            player.setSourceDevice(buffer, QUrl())
            play = ActionButton('▶ Play / pause')
            play.clicked.connect(lambda: player.pause() if player.isPlaying() else player.play())
            box.addWidget(play)
            player.errorOccurred.connect(lambda *_: info.setText(player.errorString()))
            player.durationChanged.connect(lambda ms: info.setText(f'{detail} · {ms/1000:.2f} s'))
        field = QPlainTextEdit()
        field.setReadOnly(True)
        field.setPlainText(text)
        if raw:
            field.setMaximumHeight(76)
        box.addWidget(field)
        dialog.exec()
        if raw and kind != "Image":
            player.stop()
        dialog.deleteLater()

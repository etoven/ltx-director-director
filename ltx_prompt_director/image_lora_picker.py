"""Per-edit LoRA library and active selection; global settings remain intact."""
from .director_controls import ActionButton, DirectorButtonBox
from pathlib import Path
from PySide6.QtCore import Qt, QSize, Signal, QMimeData, QTimer
from PySide6.QtGui import QPixmap, QIcon, QDrag
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QFrame,QLabel,QPushButton,
    QLineEdit,QDialog,QFormLayout,QDoubleSpinBox,
    QDialogButtonBox,QStyle,QSlider,QScrollArea,QGridLayout,QApplication)
from .lora_catalog import read_adapters, compatible
from PySide6.QtCore import QRect

MIME = 'application/x-director-image-lora'


CELL = QSize(148,166)
CARD = QSize(142,160)
PREVIEW = QSize(126,84)


class DragCard(QFrame):
    def __init__(self,path,icon,parent=None):
        super().__init__(parent);self.path=path;self.icon=icon;self.press=None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:self.press=event.position().toPoint()

    def mouseMoveEvent(self,event):
        if self.press is None or not event.buttons() & Qt.LeftButton:
            return
        if (event.position().toPoint()-self.press).manhattanLength()<QApplication.startDragDistance():
            return
        self.press=None
        data=QMimeData();data.setData(MIME,self.path.encode())
        drag=QDrag(self);drag.setMimeData(data);drag.setPixmap(self.icon.pixmap(PREVIEW))
        drag.exec(Qt.CopyAction)

    def mouseReleaseEvent(self,event):
        self.press=None


class ActiveStrip(QScrollArea):
    def __init__(self,picker):
        super().__init__();self.picker=picker
        self.setWidgetResizable(True);self.setAcceptDrops(True)
        self.viewport().setAcceptDrops(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFixedHeight(CARD.height()+16)
        self.content=QWidget();self.setWidget(self.content)
        self.cards=QHBoxLayout(self.content);self.cards.setContentsMargins(0,0,0,0);self.cards.setSpacing(6)
        self.cards.setAlignment(Qt.AlignLeft|Qt.AlignTop)

    def dragEnterEvent(self,event):
        if event.mimeData().hasFormat(MIME):event.acceptProposedAction()

    dragMoveEvent=dragEnterEvent

    def dropEvent(self,event):
        if event.mimeData().hasFormat(MIME):
            self.picker.activate(bytes(event.mimeData().data(MIME)).decode('utf-8','replace'))
            event.acceptProposedAction()


class LibraryGrid(QScrollArea):
    resized=Signal()
    def __init__(self,picker):
        super().__init__();self.picker=picker
        self.setWidgetResizable(True);self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFixedHeight(CARD.height()*2+8)
        self.content=QWidget();self.setWidget(self.content)
        self.cards=QGridLayout(self.content);self.cards.setContentsMargins(0,0,0,0);self.cards.setSpacing(6)
        self.cards.setAlignment(Qt.AlignLeft|Qt.AlignTop)
        self.columns=0

    def resizeEvent(self,event):
        super().resizeEvent(event)
        count=max(1,(self.viewport().width()+6)//(CARD.width()+6))
        if self.columns!=count:
            self.columns=count;self.resized.emit()


class ImageLoraPicker(QWidget):
    changed=Signal()
    def __init__(self,owner,profile,library):
        super().__init__();self.owner=owner
        self.kind='pony' if profile.get('image_variant')=='pony' else 'image'
        self.variant=profile.get('image_variant','4b')
        self.key=self.kind+'_loras'
        self.rows={str(Path(row['path']).expanduser().absolute()):dict(row) for row in library.get(self.key,[]) if row.get('path')}
        target = getattr(getattr(owner, 'network_render', None), 'target', None)
        self.loading = bool(target)
        self.active={}
        for row in ([] if target else profile.get(self.key,[])):
            if row.get('path') and row.get('enabled',True) and row.get('weight',1)>0:
                path=str(Path(row['path']).expanduser().absolute())
                self.rows.setdefault(path,dict(row));self.active[path]=dict(row,path=path)
        self.metadata={}
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(5)
        self.setStyleSheet('QFrame#loraSection{background:#1d232c;border:0;border-bottom:1px solid #373f4d} QScrollArea{background:transparent;border:0} QScrollArea > QWidget > QWidget{background:transparent} QLabel{color:#e3e3e3} QLineEdit{background:#171d24;color:#e3e3e3;border:1px solid #485568;border-radius:4px;padding:2px 4px} QScrollBar:vertical{background:#222a36;width:16px} QScrollBar:horizontal{background:#222a36;height:16px} QScrollBar::handle{background:#4c586a;border-radius:7px;margin:1px;min-height:28px;min-width:28px} QScrollBar::handle:hover{background:#69788b} QScrollBar::add-line,QScrollBar::sub-line{width:0;height:0}')
        upper=QFrame();upper.setObjectName('loraSection');top=QVBoxLayout(upper)
        top.setContentsMargins(7,6,7,6);top.setSpacing(4)
        title=QHBoxLayout();heading=QLabel('ACTIVE LoRAs');heading.setStyleSheet('font-weight:700;color:#e8ebf0');title.addWidget(heading,1);top.addLayout(title)
        hint=QLabel('Drag LoRAs here to use them in this edit.');hint.setWordWrap(True);hint.setStyleSheet('color:#aeb5bc;font-size:11px');top.addWidget(hint)
        self.active_tiles=ActiveStrip(self);top.addWidget(self.active_tiles)
        layout.addWidget(upper)
        lower=QFrame();lower.setObjectName('loraSection');bottom=QVBoxLayout(lower);bottom.setContentsMargins(7,6,7,6);bottom.setSpacing(4)
        title=QHBoxLayout();heading=QLabel('LoRA LIBRARY');heading.setStyleSheet('font-weight:700;color:#e8ebf0');title.addWidget(heading,1)
        self.count=QLabel('');title.addWidget(self.count);bottom.addLayout(title)
        self.search=QLineEdit();self.search.setPlaceholderText('Search adapter names and triggers…');self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_library);bottom.addWidget(self.search)
        self.library_tiles=LibraryGrid(self);self.library_tiles.resized.connect(lambda:QTimer.singleShot(0,self.refresh_library))
        bottom.addWidget(self.library_tiles,1)
        layout.addWidget(lower)
        self.refresh()
        if target:
            self.saved_rows = profile.get(self.key) if profile.get('_restore_loras') else None
            from .network_loras import fetch_tiles
            self.search.setEnabled(False)
            self.count.setText('Loading from host…')
            owner.start_disk_job(fetch_tiles, (dict(target), self.variant), self.host_loaded,
                                 self.host_failed, activity=False)
        elif self.rows:
            owner.start_disk_job(read_adapters,(tuple(self.rows),),self.loaded,lambda _:None,activity=False)

    def host_failed(self, message):
        from shiboken6 import isValid
        if not isValid(self):
            return
        self.search.setPlaceholderText('Host LoRAs unavailable. Reopen to retry.')
        self.search.setToolTip(str(message))
        self.count.setText('Unavailable')

    def host_loaded(self, result):
        from shiboken6 import isValid
        if not isValid(self):
            return
        self.rows, self.metadata = result
        for row in self.rows.values() if self.saved_rows is None else self.saved_rows:
            if not row.get('enabled', True) or row.get('weight', 1) <= 0:
                continue
            path = row['path']
            if path not in self.rows:
                matches = [p for p in self.rows if Path(p).name == Path(path).name]
                if len(matches) != 1:
                    self.rows[path] = dict(row)
                else:
                    path = matches[0]
            self.active[path] = dict(row, path=path)
        self.loading = False
        self.search.setEnabled(True)
        self.refresh()
        self.changed.emit()

    def loaded(self,infos):
        from shiboken6 import isValid
        if not isValid(self):return
        self.metadata.update({info['path']:info for info in infos});self.refresh()

    def value(self):
        return [dict(row,enabled=True) for row in self.active.values()]

    def adapter_icon(self,path):
        image=self.metadata.get(path,{}).get('thumbnail')
        return QIcon(QPixmap.fromImage(image)) if image is not None else self.style().standardIcon(QStyle.SP_FileIcon)

    @staticmethod
    def clear_layout(layout):
        while layout.count():
            item=layout.takeAt(0)
            widget=item.widget()
            if widget:
                widget.hide();widget.deleteLater()

    def refresh(self):
        cards=self.active_tiles.cards
        self.clear_layout(cards)
        for path in self.active:
            cards.addWidget(self.card(path,True))
        drop=QFrame();drop.setObjectName('dropCard');drop.setFixedSize(CARD)
        drop.setStyleSheet('QFrame#dropCard{background:transparent;border:2px dashed #526073;border-radius:9px}')
        box=QVBoxLayout(drop);box.setContentsMargins(7,7,7,7);box.setSpacing(4)
        box.addStretch()
        plus=QLabel('+');plus.setStyleSheet('font-size:30px;color:#a4aab0');plus.setAlignment(Qt.AlignCenter)
        hint=QLabel('Drop LoRA here');hint.setWordWrap(True);hint.setAlignment(Qt.AlignCenter)
        box.addWidget(plus);box.addWidget(hint);box.addStretch()
        drop.setAttribute(Qt.WA_TransparentForMouseEvents)
        cards.addWidget(drop)
        self.active_tiles.content.setMinimumWidth(cards.minimumSize().width())
        self.refresh_library()

    def card(self,path,active=False):
        row=(self.active if active else self.rows)[path]
        info=self.metadata.get(path,{})
        card=QFrame() if active else DragCard(path,self.adapter_icon(path));card.setObjectName('adapterCard');card.setFixedSize(CARD)
        outline='#a17af3' if active else '#485567'
        card.setStyleSheet(f'QFrame#adapterCard{{background:#29313e;border:1px solid {outline};border-radius:9px;}}')
        layout=QVBoxLayout(card);layout.setContentsMargins(7,6,7,6);layout.setSpacing(3)
        header=QHBoxLayout();header.setContentsMargins(0,0,0,0);header.setSpacing(2)
        grip=QLabel('⠿');grip.setStyleSheet('color:#8593a6;font-size:15px');grip.setFixedHeight(18)
        header.addWidget(grip);header.addStretch()
        if active:
            remove=ActionButton('× Remove', compact=True);remove.setToolTip('Remove this adapter')
            remove.setStyleSheet('QPushButton{font-size:10px;color:#e3e3e3;padding:0 5px;background:#303b49;border:1px solid #4a586b;border-radius:4px}')
            remove.clicked.connect(lambda:self.remove(path));header.addWidget(remove)
        elif path in self.active:
            tag=QLabel('Active');tag.setStyleSheet('color:#b59aff;font-size:10px');header.addWidget(tag)
        layout.addLayout(header)
        thumb=QLabel();thumb.setObjectName('loraThumbnail');thumb.setAlignment(Qt.AlignCenter)
        thumb.setFixedSize(PREVIEW)
        image=info.get('thumbnail')
        if image is not None and not image.isNull():
            pixmap=QPixmap.fromImage(image).scaled(PREVIEW,Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation)
            rect=QRect(0,0,PREVIEW.width(),PREVIEW.height());rect.moveCenter(pixmap.rect().center())
            thumb.setPixmap(pixmap.copy(rect))
        else:
            thumb.setPixmap(self.adapter_icon(path).pixmap(QSize(46,46)))
            thumb.setStyleSheet('background:#232a32;border:0;border-radius:5px')
        layout.addWidget(thumb,0,Qt.AlignHCenter)
        name=info.get('name') or Path(path).stem
        if active:
            title=QPushButton()
            title.setStyleSheet('QPushButton{background:transparent;border:0;padding:0;color:#eee;font-size:11px}')
            title.clicked.connect(lambda:self.configure(path))
        else:
            title=QLabel();title.setAlignment(Qt.AlignCenter);title.setStyleSheet('color:#eee;font-size:11px')
        title.setFixedHeight(20)
        title.setText(title.fontMetrics().elidedText(name,Qt.ElideRight,PREVIEW.width()-4))
        title.setToolTip(name+'\n'+row.get('trigger',''));layout.addWidget(title)
        if active:
            weight_row=QHBoxLayout();weight_row.setSpacing(3)
            weight=QSlider(Qt.Horizontal);weight.setRange(0,100);weight.setFixedHeight(17)
            weight.setStyleSheet('QSlider{background:transparent;border:0;padding:0} QSlider::groove:horizontal{height:4px;background:#3a4555;border-radius:2px} QSlider::sub-page:horizontal{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #5c6fe7,stop:1 #9b62e9);border-radius:2px} QSlider::handle:horizontal{width:9px;margin:-3px 0;border-radius:5px;background:#f4f4fa;border:1px solid #9467f0}')
            weight.setValue(round(float(row.get('weight',1))*100));weight.setToolTip('LoRA weight')
            number=QLabel(f"{weight.value()/100:.2f}");number.setFixedWidth(29);number.setStyleSheet('font-size:10px;color:#dce2e9')
            weight_row.addWidget(weight,1);weight_row.addWidget(number);layout.addLayout(weight_row)
            def adjusted(value):
                row['weight']=value/100;number.setText(f'{row["weight"]:.2f}');self.changed.emit()
            weight.valueChanged.connect(adjusted)
        else:
            layout.addSpacing(17)
            # Labels do not intercept the card's drag gesture.
            for child in card.findChildren(QLabel):
                child.setAttribute(Qt.WA_TransparentForMouseEvents)
        return card

    def remove(self,path):
        if self.active.pop(path,None) is not None:
            self.refresh();self.changed.emit()

    def refresh_library(self,*_):
        query=self.search.text().casefold()
        cards=self.library_tiles.cards
        self.clear_layout(cards)
        columns=max(1,(self.library_tiles.viewport().width()+6)//(CARD.width()+6))
        count=0
        for path,row in self.rows.items():
            base=self.metadata.get(path,{}).get('base_model')
            if base and not compatible(base,self.kind,self.variant):continue
            if query and query not in (Path(path).stem+' '+row.get('trigger','')+' '+self.metadata.get(path,{}).get('triggers','')).casefold():continue
            cards.addWidget(self.card(path),count//columns,count%columns)
            count+=1
        rows=max(1,min(2,(count+columns-1)//columns))
        height=rows*(CARD.height()+6)
        if self.library_tiles.height()!=height:self.library_tiles.setFixedHeight(height)
        if self.search.isEnabled():self.count.setText(f'{count} available')

    def activate(self,path):
        if path not in self.rows or path in self.active:return
        base=self.metadata.get(path,{}).get('base_model')
        if base and not compatible(base,self.kind,self.variant):return
        self.active[path]=dict(self.rows[path],path=path,enabled=True)
        self.refresh();self.changed.emit()

    def configure(self,path):
        if path not in self.active:return
        row=self.active[path];dialog=QDialog(self);dialog.setWindowTitle(Path(path).stem)
        form=QFormLayout(dialog)
        form.setContentsMargins(24, 24, 24, 24)
        triggers=QLineEdit(row.get('trigger',''));form.addRow('Trigger words',triggers)
        weight=QDoubleSpinBox();weight.setRange(0,1);weight.setSingleStep(.05);weight.setValue(float(row.get('weight',1)))
        form.addRow('Weight',weight)
        suggested=self.metadata.get(path,{}).get('triggers','')
        if suggested:
            use=ActionButton('Use suggested triggers');use.clicked.connect(lambda:triggers.setText(suggested));form.addRow('',use)
        buttons=DirectorButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            row.update(trigger=triggers.text().strip(),weight=weight.value())
            self.refresh();self.changed.emit()

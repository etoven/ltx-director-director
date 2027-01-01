"""Shared native artwork cards for the active strip and the library."""
from PySide6.QtCore import Qt, QRect, QPoint, QSize, QMimeData
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QDrag
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QVBoxLayout, QPushButton,
                               QStyle, QStyledItemDelegate, QWidget)
from .instruction_design import label

MOVE = 'application/x-director-active-instruction'

WORKSPACE = """
QWidget {background:transparent}
QWidget#effectsPanel {background:#202020}
QFrame#mast {background:#292929;border:0;border-bottom:1px solid #474747}
QFrame#section {background:#292929;border:1px solid #474747;border-radius:10px}
QLabel#heading {font-size:13px;font-weight:700;color:#f3f6fb}
QLabel#muted {font-size:12px;color:#bcbcbc}
QLabel#workspaceTitle {font-size:15px;font-weight:700;color:#f6f9fd}
QLabel#projectName {font-size:14px;color:#bcbcbc}
QLabel#badge {background:#393939;border:1px solid #777777;border-radius:4px;font-weight:600;font-size:10px;padding:2px 6px}
QFrame#baseline {border:1px solid #555555;border-radius:9px;background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #393939,stop:1 #333333)}
QCheckBox {font-size:12px;color:#f2f6fc}
QPushButton,QToolButton,QComboBox {padding:4px 7px;background:#333333;border:1px solid #555555;border-radius:6px;color:#e3e3e3;font-size:12px}
QPushButton:hover,QToolButton:hover,QPushButton:checked,QToolButton:checked {border-color:#6ea8ff;background:#393939;color:#e3f4ff}
QPushButton#remove {min-height:0;background:#333333;border-color:#555555;padding:1px 6px;font-size:11px}
QPushButton#remove:hover {background:#51303c;border-color:#ee8290}
QPushButton#editBase {min-height:0;background:#333333;border-color:#555555;color:#e3e3e3;font-size:11px;padding:3px 7px}
QLineEdit#search {border:1px solid #555555;border-radius:6px;background:#202020;color:#e3e3e3;font-size:13px;padding:4px 8px}
QListWidget#effectTiles,QWidget#activeStrip {border:0;background:transparent}
QComboBox::drop-down {background:transparent;border:0;width:19px}
QComboBox {padding-right:19px}
QComboBox QAbstractItemView {background:#292929;color:#eee}
QScrollBar:vertical {background:transparent;width:7px}
QScrollBar:horizontal {background:transparent;height:7px}
QScrollBar::handle {background:#555555;border-radius:3px;min-width:20px;min-height:20px}
QScrollBar::add-line,QScrollBar::sub-line {height:0;width:0}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent}
"""


class Lock(QWidget):
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#acacac'), 1.8))
        p.drawArc(5,2,9,11,0,180*16)
        p.drawRoundedRect(2,8,15,10,2,2)
        p.end()


class Blueprint(QWidget):
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(self.width()/150, self.height()/116)
        p.setPen(QPen(QColor('#474747'), .7))
        for x in (27, 34, 83, 113, 122):
            p.drawLine(x, 4, x, 114)
        for y in (18, 57, 99):
            p.drawLine(2, y, 148, y)
        p.setPen(QPen(QColor('#bcbcbc'), 1.15))
        page = QPainterPath()
        page.moveTo(38, 103)
        for x, y in [(38,18),(84,18),(109,42),(109,103),(38,103)]:
            page.lineTo(x,y)
        p.fillPath(page, QColor('#474747'))
        p.drawPath(page)
        p.drawLine(84,18,84,42)
        p.drawLine(84,42,109,42)
        for y, length in [(39,25),(44,22),(50,53),(55,48),(61,36),(77,51),(83,27),(91,36)]:
            p.drawLine(46,y,46+length,y)
        for x,y,w,h in [(54,65,39,7),(4,24,27,17),(96,85,48,26)]:
            p.setBrush(QColor('#555555'))
            p.drawRoundedRect(x,y,w,h,3,3)
            for k in range(5,h-3,5):
                p.drawLine(x+5,y+k,x+w-6,y+k)
        p.end()


class BaselineCard(QFrame):
    def __init__(self, enabled):
        super().__init__()
        self.setObjectName('baseline')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14,12,14,11)
        layout.setSpacing(5)
        row = QHBoxLayout()
        row.addWidget(label('BASELINE INSTRUCTIONS'))
        row.addStretch()
        row.addWidget(enabled)
        layout.addLayout(row)
        layout.addWidget(label('PERSISTENT • USER','badge'),0,Qt.AlignLeft)
        body = QHBoxLayout()
        copy = QVBoxLayout()
        copy.setSpacing(4)
        actions = QHBoxLayout()
        lock = Lock()
        lock.setFixedSize(20,20)
        actions.addWidget(lock)
        actions.addStretch()
        copy.addStretch()
        copy.addLayout(actions)
        copy.addWidget(label('Personal instructions'))
        desc = label('Your own guidance for generation and refinement across projects.', 'muted')
        desc.setWordWrap(True)
        copy.addWidget(desc)
        self.edit = QPushButton('Edit Baseline…')
        self.edit.setObjectName('editBase')
        actions.addWidget(self.edit)
        copy.addSpacing(8)
        body.addLayout(copy, 3)
        self.art = Blueprint()
        body.addWidget(self.art, 2)
        layout.addLayout(body,1)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.art.setVisible(self.width() >= 335 * self.fontMetrics().height() / 14)


def artwork(painter, rect, icon):
    if icon.isNull():
        return
    pix = icon.pixmap(QSize(480,310))
    if pix.isNull():
        return
    painter.save()
    path = QPainterPath()
    path.addRoundedRect(rect,5,5)
    painter.setClipPath(path)
    source = pix.rect()
    factor = min(source.width()/max(1,rect.width()), source.height()/max(1,rect.height()))
    crop = QRect(0,0,round(rect.width()*factor),round(rect.height()*factor))
    crop.moveCenter(source.center())
    painter.drawPixmap(rect,pix,crop)
    painter.restore()


def paint_card(p, r, icon, title, *, active=False, selected=False, hover=False, listing=False, scale=1.0):
    p.save()
    p.translate(r.topLeft())
    p.scale(scale, scale)
    r = QRect(0, 0, round(r.width()/scale), round(r.height()/scale))
    p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    fill = QLinearGradient(r.topLeft(),r.bottomRight())
    fill.setColorAt(0,QColor('#393939' if selected else '#393939'))
    fill.setColorAt(1,QColor('#393939' if selected else '#333333'))
    p.setBrush(fill)
    p.setPen(QPen(QColor('#6ea8ff' if selected else '#777777' if hover else '#555555'),1.6 if selected else 1))
    p.drawRoundedRect(r,9,9)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor('#777777'))
    grip = QPoint(r.x()+16 if active or listing else r.center().x()-2,r.y()+11 if not listing else r.center().y()-5)
    for x in (0,5):
        for y in (0,5,10):
            p.drawRect(grip.x()+x,grip.y()+y,2,2)
    if listing:
        thumb = QRect(r.x()+30,r.y()+6,round((r.height()-12)/.59),r.height()-12)
        text = r.adjusted(thumb.right()+12,0,-8,0)
    else:
        inset = max(8,round(r.width()*.067))
        thumb = r.adjusted(inset,36 if active else 28,-inset,-46)
        text = QRect(r.left()+7,thumb.bottom()+3,r.width()-14,40)
    artwork(p,thumb,icon)
    font = p.font()
    font.setPixelSize(max(12,min(16,round(r.width()/16))) if not listing else 13)
    p.setFont(font)
    p.setPen(QColor('#e3e3e3'))
    fm = p.fontMetrics()
    words = title.split()
    first = ''
    while words and fm.horizontalAdvance((first+' '+words[0]).strip()) <= text.width():
        first = (first+' '+words.pop(0)).strip()
    if not first and words:
        first = fm.elidedText(words.pop(0),Qt.ElideRight,text.width())
    if words:
        first += '\n'+fm.elidedText(' '.join(words),Qt.ElideRight,text.width())
    p.drawText(text,Qt.AlignVCenter | (Qt.AlignLeft if listing else Qt.AlignHCenter),first)
    p.restore()


class LibraryDelegate(QStyledItemDelegate):
    def paint(self,painter,option,index):
        listing = self.parent().panel.list_view.isChecked()
        paint_card(painter,option.rect.adjusted(3,3,-4,-4),index.data(Qt.DecorationRole),
                   index.data(Qt.DisplayRole),listing=listing,scale=self.parent().panel.card_scale,
                   selected=bool(option.state & QStyle.State_Selected),
                   hover=bool(option.state & QStyle.State_MouseOver))


class ActiveCard(QWidget):
    def __init__(self, strip, index, entry, selected):
        super().__init__()
        self.strip, self.entry, self.index = strip, entry, index
        self.selected = selected
        self.icon = strip.panel.entry_icon(entry)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(entry['name'])
        self.setToolTip(entry['name']+'\n'+entry['prompt']+'\nDrag to reorder. Click to edit.')
        self.remove = QPushButton('×  Remove',self)
        self.remove.setObjectName('remove')
        self.remove.clicked.connect(lambda: strip.change(index,0))
        self.start = None

    def resizeEvent(self,event):
        self.position_remove()

    def position_remove(self):
        scale = self.strip.panel.card_scale
        self.remove.setGeometry(self.width()-round(85*scale),round(8*scale),round(77*scale),round(22*scale))

    def paintEvent(self,event):
        p = QPainter(self)
        paint_card(p,self.rect().adjusted(2,2,-2,-2),self.icon,self.entry['name'],
                   active=True,scale=self.strip.panel.card_scale,selected=self.selected or self.hasFocus(),hover=self.underMouse())
        p.end()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.start=event.position().toPoint()

    def mouseMoveEvent(self,event):
        if self.start is None or (event.position().toPoint()-self.start).manhattanLength()<QApplication.startDragDistance():
            return
        self.start=None
        data=QMimeData()
        data.setData(MOVE,self.entry['id'].encode())
        drag=QDrag(self)
        drag.setMimeData(data)
        drag.setPixmap(self.grab())
        drag.exec(Qt.MoveAction)

    def mouseReleaseEvent(self,event):
        if self.start is not None and event.button()==Qt.LeftButton:
            self.start=None
            self.strip.panel.edit(self.entry)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Left,Qt.Key_Right):
            delta=-1 if event.key()==Qt.Key_Left else 1
            if 0<=self.index+delta<len(self.strip.entries):
                self.strip.change(self.index,delta)
        elif event.key() in (Qt.Key_Return,Qt.Key_Enter):
            self.strip.panel.edit(self.entry)
        else:
            super().keyPressEvent(event)


class DropTile(QFrame):
    def __init__(self):
        super().__init__()
        self.setStyleSheet('QFrame#drop {border:2px dashed #555555;border-radius:9px;background:transparent}')
        self.setObjectName('drop')
        layout=QVBoxLayout(self)
        layout.setSpacing(5)
        layout.addStretch()
        plus=label('+')
        plus.setStyleSheet('font-size:34px;font-weight:300;color:#bcbcbc')
        layout.addWidget(plus,0,Qt.AlignCenter)
        text=label('Drag and drop library tiles here to add user instructions','muted')
        text.setAlignment(Qt.AlignCenter)
        text.setWordWrap(True)
        layout.addWidget(text)
        layout.addStretch()

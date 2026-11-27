"""Timeline brackets for independently rendered video blocks."""
from PySide6.QtCore import Qt, QRectF, QSize
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget, QComboBox, QSizePolicy, QStylePainter, QStyleOptionComboBox, QStyle, QMenu, QToolButton

from .blend_conditioning import available_join_reference_counts
from .blend_timing import DEFAULT_SECONDS


def preview_bounds(card,viewport):
    from PySide6.QtCore import QPoint
    preview=card.preview;point=preview.mapTo(viewport,QPoint(0,0));pixmap=preview.pixmap()
    height=min(preview.height(),pixmap.height()) if pixmap and not pixmap.isNull() else preview.height()
    top=point.y()+(preview.height()-height)//2
    return top,top+height


class BlendComboBox(QComboBox):
    def __init__(self,side=False):
        super().__init__();self.side=side
        self.setMinimumWidth(0);self.setMinimumContentsLength(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
    def paintEvent(self,event):
        painter=QStylePainter(self);option=QStyleOptionComboBox();self.initStyleOption(option)
        if self.width()<150:
            option.currentText=('←' if self.currentData()=='source' else '→') if self.side else ''
            self.setIconSize(QSize(12,12))
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox,option)
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel,option)


class ExtensionBrackets(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner=owner
        self.setFixedHeight(42)
        self.setMouseTracking(True)
        self.group_resize = None
        self.delete_button = QToolButton(self)
        self.delete_button.setText('×')
        self.delete_button.setAccessibleName('Delete timeline group')
        self.delete_button.setToolTip('Delete this entire timeline group')
        self.delete_button.clicked.connect(lambda: self.owner.timeline_groups.delete(self.hover_group))
        self.delete_button.hide()
        self.link_buttons = {}
        self.hover_group = None
        self.setToolTip('Each bracket is one render block. Select a segment to edit that group using the timeline settings below. Joins blend without adding time.')

    def spans(self):
        result=[]
        for row, segment in enumerate(self.owner.segments):
            item=self.owner.timeline.item(row)
            if item is None:continue
            rect=self.owner.timeline.visualItemRect(item)
            if result and result[-1][0]==segment.render_group:
                result[-1][2]=rect.right()
            else:
                gap=self.owner.extension_chrome()[row]
                result.append([segment.render_group,rect.left()+gap,rect.right()])
        return result

    def position_links(self, spans):
        visible = set()
        for group, left, right in spans:
            link = self.owner.linked_group(group)
            if not link or right < 0 or left >= self.width():
                continue
            visible.add(group)
            button = self.link_buttons.get(group)
            if button is None:
                button = QToolButton(self)
                button.setText('↗')
                button.setAccessibleName('Open linked source project')
                button.setToolTip('Open linked source project')
                button.clicked.connect(lambda checked=False, key=group: self.open_source(key))
                self.link_buttons[group] = button
            end = min(right, self.width())
            button.setGeometry(max(0, left, end-55), 0, 20, 20)
            button.show()
        for group in self.link_buttons.keys() - visible:
            self.link_buttons.pop(group).deleteLater()

    def open_source(self, group):
        link = self.owner.linked_group(group)
        if link:
            self.owner.open_library_project(project_id=link['id'], reveal=True)

    def group_blend_counts(self, groups):
        counts = {group: [None, None] for group in groups}
        for previous, following in zip(groups, groups[1:]):
            box = self.owner._extension_boxes.get(following)
            if box is not None:
                outgoing, incoming = box.diagram.reference_counts
                counts[previous][1] = outgoing
                counts[following][0] = incoming
        return counts

    def contextMenuEvent(self, event):
        group = next((key for key, left, right in self.spans() if left <= event.pos().x() <= right), None)
        if group is None:
            return
        actions = self.owner.timeline_groups
        menu = QMenu(self)
        menu.addAction('Make group its own project', lambda: actions.extract(group))
        link = self.owner.render_group_options.get(str(group), {}).get('projectLink')
        if link:
            menu.addAction('Open linked source project', lambda: self.owner.open_library_project(project_id=link['id'], reveal=True))
        menu.addAction('Replace with linked project…', lambda: actions.choose_link(group))
        menu.addAction('Add linked project group…', lambda: actions.choose_link())
        menu.addSeparator()
        menu.addAction('Delete entire group', lambda: actions.delete(group))
        menu.exec(event.globalPos())

    def leaveEvent(self, event):
        self.delete_button.hide()
        super().leaveEvent(event)

    def mouseMoveEvent(self, event):
        if self.group_resize is not None:
            origin, duration, scale = self.group_resize
            delta = (event.globalPosition().x() - origin) / scale
            self.owner.requested_length.setValue(max(.01, duration + delta))
            event.accept()
            return
        groups = list(self.owner.render_groups())
        for group, left, right in self.spans():
            if left <= event.position().x() <= right:
                self.hover_group = group
                self.delete_button.setGeometry(max(0, min(right, self.width())-33), 0, 20, 20)
                self.delete_button.setVisible(right-left >= 55)
                resize = right - event.position().x() < 10 and not self.owner.ai_busy and not self.owner.linked_group(group)
                self.setCursor(Qt.CursorShape.SizeHorCursor if resize else Qt.CursorShape.ArrowCursor)
                incoming, outgoing = self.group_blend_counts(groups)[group]
                details = [f'Group {groups.index(group)+1} · {self.owner.render_group_duration(group):g} s']
                if incoming is not None:
                    details.append(f'{incoming} incoming reference frames')
                if outgoing is not None:
                    details.append(f'{outgoing} outgoing reference frames')
                self.setToolTip('Drag to resize the group' if resize else ' · '.join(details))
                break
        else:
            self.delete_button.hide()
            self.unsetCursor()
            self.setToolTip('Select a render group')
        super().mouseMoveEvent(event)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            for group,left,right in self.spans():
                if left<=event.position().x()<=right:
                    row=next(i for i,s in enumerate(self.owner.segments) if s.render_group==group)
                    self.owner.timeline.setCurrentRow(row)
                    if right - event.position().x() < 10 and not self.owner.ai_busy and not self.owner.linked_group(group):
                        self.group_resize = (event.globalPosition().x(), self.owner.render_group_duration(group),
                                             max(.1, self.owner.pixels_per_second))
                        self.grabMouse()
                    event.accept();return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self.group_resize is not None and event.button() == Qt.MouseButton.LeftButton:
            self.group_resize = None
            self.releaseMouse()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(),QColor('#171f24'))
        painter.scale(1, self.height() / 42)
        selected=self.owner.current_segment()
        groups = list(self.owner.render_groups())
        counts = self.group_blend_counts(groups)
        spans = self.spans()
        self.position_links(spans)
        for group,left,right in spans:
            if right<0 or left>self.width():continue
            active=selected and selected.render_group==group
            linked = self.owner.linked_group(group)
            color = QColor('#969696' if linked else '#9bdacb' if active else '#638f9e')
            painter.setPen(QPen(color,2 if active else 1))
            left+=3;right-=3
            painter.drawLine(left,25,left,9);painter.drawLine(left,9,right,9);painter.drawLine(right,9,right,25)
            if right - left > 16:
                painter.drawLine(right-3,13,right-3,22)
            length=self.owner.render_group_duration(group)
            group_label = f'Group {groups.index(group)+1}'
            link = self.owner.render_group_options.get(str(group), {}).get('projectLink', {})
            title = f'{group_label} · {length:g} s' + (' · Linked (read-only)' if link else '')
            visible_left=max(0,left);visible_right=min(self.width(),right)
            if linked:
                visible_right = max(visible_left, visible_right-55)
            available = max(0, visible_right-visible_left-12)
            metrics = painter.fontMetrics()
            label = title if metrics.horizontalAdvance(title) <= available else group_label
            label = metrics.elidedText(label, Qt.TextElideMode.ElideRight, available)
            width=painter.fontMetrics().horizontalAdvance(label)+10
            rect=QRectF((visible_left+visible_right-width)/2,0,width,19)
            painter.fillRect(rect,QColor('#171f24'));painter.drawText(rect,Qt.AlignmentFlag.AlignCenter,label)
            incoming, outgoing = counts[group]
            shares = [(incoming, 'In', Qt.AlignmentFlag.AlignLeft, '#85ddd1'),
                      (outgoing, 'Out', Qt.AlignmentFlag.AlignRight, '#f0b276')]
            width = max(0, visible_right - visible_left - 10)
            label_width = width / 2 if incoming is not None and outgoing is not None else width
            for index, (count, direction, alignment, color) in enumerate(shares):
                if count is None:
                    continue
                label = f'{direction} {count}f'
                if metrics.horizontalAdvance(label) > label_width:
                    label = f'{count}f'
                if metrics.horizontalAdvance(label) > label_width:
                    continue
                x = visible_left + 5 + (width - label_width if index else 0)
                painter.setPen(QColor(color))
                painter.drawText(QRectF(x, 22, label_width, 18), alignment, label)



class BlendEdgeHandle(QWidget):
    def __init__(self,control,side):
        super().__init__();self.control=control;self.side=side;self.anchor=None
        self.setFixedWidth(8);self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setToolTip('Drag to adjust blend length')

    def paintEvent(self,event):
        painter=QPainter(self);painter.setPen(QPen(QColor('#79a4a9'),1))
        middle=self.height()//2
        for offset in (-9,-3,3,9):painter.drawLine(2,middle+offset,5,middle+offset)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.anchor=event.globalPosition().x();self.original=self.control.length.value();self.grabMouse();event.accept()

    def mouseMoveEvent(self,event):
        if self.anchor is None:return
        delta=2*(event.globalPosition().x()-self.anchor)/max(.001,self.control.owner.pixels_per_second)
        self.control.length.setValue(max(0,min(15,self.original+delta*self.side)))
        event.accept()

    def mouseReleaseEvent(self,event):
        if self.anchor is not None:self.releaseMouse();self.anchor=None;event.accept()


class BlendControl(QWidget):
    """A single mix region, resized directly by its two timeline edges."""
    def __init__(self,owner,group):
        super().__init__()
        from PySide6.QtWidgets import QVBoxLayout,QHBoxLayout,QLabel,QDoubleSpinBox,QComboBox
        from .shot_sequence import MODES
        self.owner=owner;self.group=group
        self.setToolTip('Drag either edge to change blend length. Right-click for blend mode and side at narrow zoom.');self.setObjectName('extensionBlendBox');self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground,True)
        self.setStyleSheet('#extensionBlendBox{background:#14262d;border-top:1px solid #63868e;border-bottom:1px solid #63868e;border-left:0;border-right:0;} QLabel{background:transparent;border:0;color:#b9dfd7}')
        row=QHBoxLayout(self);row.setContentsMargins(0,2,0,2);row.setSpacing(1)
        from PySide6.QtWidgets import QLayout
        row.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.setMinimumWidth(0)
        self.left_handle=BlendEdgeHandle(self,-1);row.addWidget(self.left_handle)
        setting=owner.extension_transition(group);self._last_blend_length=setting['overlap'] or DEFAULT_SECONDS
        # Internal bounded value; the only visible length controls are the edges.
        self.length=QDoubleSpinBox(self);groups=list(owner.render_groups());index=groups.index(group)
        maximum=min(owner.render_group_duration(group),owner.render_group_duration(groups[index-1]))
        self.length.setRange(0,maximum);self.length.setDecimals(4)
        self.length.setValue(0 if setting['blend']=='cut' else setting['overlap']);self.length.hide()
        middle=QVBoxLayout();middle.setContentsMargins(0,0,0,0);middle.setSpacing(2)
        self.title=QLabel(self);self.title.hide()
        self.diagram=BlendDiagram(owner,group);middle.addWidget(self.diagram,1)
        self.mode=BlendComboBox();self.mode.setMinimumWidth(0);self.mode.setMinimumContentsLength(1)
        self.mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon);self.mode.setAccessibleName('Blend mode')
        for mode in MODES:self.mode.addItem(blend_type_icon(mode),'Hard cut' if mode=='cut' else mode.replace('_',' ').title(),mode)
        self.mode.setCurrentIndex(self.mode.findData(setting['blend']));self.mode.setFixedHeight(22);self.mode.setStyleSheet('QComboBox{padding:1px 20px 1px 3px;min-height:0;}');middle.addWidget(self.mode)
        self.side=BlendComboBox(True);self.side.addItem('Source side','source');self.side.addItem('Destination side','destination')
        self.side.setCurrentIndex(self.side.findData(setting['side']));self.side.setAccessibleName('Blend overlap side');self.side.setFixedHeight(22);self.side.setStyleSheet('QComboBox{padding:1px 20px 1px 3px;min-height:0;}');middle.addWidget(self.side)
        row.addLayout(middle,1)
        self.right_handle=BlendEdgeHandle(self,1);row.addWidget(self.right_handle)
        def title():
            index=list(owner.render_groups()).index(group)
            self.title.setText(f'{index} → {index+1} · {self.length.value():g} s')
        def update():
            from .blend_timing import blend_seconds
            cut = self.mode.currentData() == 'cut'
            previous = self.length.value()
            self.mode.setToolTip(self.mode.currentText())
            if cut and previous:
                self._last_blend_length = previous
            snapped = blend_seconds(previous or self._last_blend_length, maximum, cut=cut)
            self.length.blockSignals(True)
            self.length.setValue(snapped)
            self.length.blockSignals(False)
            if snapped:
                self._last_blend_length = snapped
            self.length.setEnabled(not cut);self.left_handle.setEnabled(not cut);self.right_handle.setEnabled(not cut)
            owner.set_extension_transition(group,self._last_blend_length if cut else self.length.value(),self.mode.currentData())
            title();self.diagram.update_details()
        self.length.valueChanged.connect(update);self.mode.currentIndexChanged.connect(update)
        def side_changed():
            owner.set_extension_side(group,self.side.currentData())
            owner.extension_brackets.update()
            self.diagram.update_details()
        self.side.currentIndexChanged.connect(side_changed)
        title()
        for control in (self.length,self.left_handle,self.right_handle):control.setEnabled(setting['blend']!='cut')

    def contextMenuEvent(self,event):
        from PySide6.QtWidgets import QMenu
        from .shot_sequence import MODES
        menu=QMenu(self)
        for mode in MODES:
            action=menu.addAction(blend_type_icon(mode),'Hard cut' if mode=='cut' else mode.replace('_',' ').title())
            action.setCheckable(True);action.setChecked(self.mode.currentData()==mode)
            action.triggered.connect(lambda checked=False,value=mode:self.mode.setCurrentIndex(self.mode.findData(value)))
        menu.addSeparator()
        for label,side in [('Source side','source'),('Destination side','destination')]:
            action=menu.addAction(label);action.setCheckable(True);action.setChecked(self.side.currentData()==side)
            action.triggered.connect(lambda checked=False,value=side:self.side.setCurrentIndex(self.side.findData(value)))
        menu.exec(event.globalPos())

    def resizeEvent(self,event):
        super().resizeEvent(event)
        width=max(1,min(8,self.width()//10))
        self.left_handle.setFixedWidth(width);self.right_handle.setFixedWidth(width)
        available=max(0,self.width()-2*width-4)
        self.mode.setMaximumWidth(available)
        self.side.setMaximumWidth(available)
        for control in (self.mode, self.side):
            control.setVisible(available >= 70)
        self.mode.setToolTip(self.mode.currentText());self.side.setToolTip(self.side.currentText())



def blend_type_icon(mode):
    from PySide6.QtGui import QIcon,QPixmap
    image=QPixmap(28,22);image.fill(Qt.GlobalColor.transparent)
    painter=QPainter(image)
    draw_blend_curves(painter,QRectF(2,2,24,18),mode)
    painter.end()
    return QIcon(image)


def draw_blend_curves(painter,rect,mode):
    from PySide6.QtGui import QPainterPath
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for incoming,color in [(False,'#f0b276'),(True,'#85ddd1')]:
        path=QPainterPath()
        for step in range(41):
            alpha=step/40
            if mode=='cut':value=0 if alpha<.5 else 1
            elif mode=='filmic_crossfade':value=alpha**(1/2.2)
            elif mode=='perceptual_crossfade':value=alpha*alpha*(3-2*alpha)
            else:value=alpha
            if not incoming:value=1-value
            x=rect.left()+alpha*rect.width();y=rect.bottom()-value*rect.height()
            if step:path.lineTo(x,y)
            else:path.moveTo(x,y)
        painter.setPen(QPen(QColor(color),2));painter.drawPath(path)


class BlendDiagram(QWidget):
    def __init__(self,owner,group):
        super().__init__();self.owner=owner;self.group=group
        self.setObjectName("extensionBlendDiagram")
        self.setMinimumHeight(36)
        self.update_details()

    def update_details(self):
        setting = self.owner.extension_transition(self.group)
        outgoing, incoming = self.reference_counts = available_join_reference_counts(self.owner, self.group)
        if setting['blend'] == 'cut':
            details = 'Hard cut · 0 outgoing references · 0 incoming references'
        else:
            details = (f'{outgoing} outgoing reference frames · {incoming} incoming reference frames'
                       f' · {setting["overlap"]:.3f} s blend')
        self.setToolTip(details)
        self.setAccessibleName(details)
        self.update()

    def edge_paths(self):
        groups=list(self.owner.render_groups().items())
        index=next((i for i,(group,_) in enumerate(groups) if group==self.group),0)
        if not index:return []
        before=groups[index-1][1][-1];after=groups[index][1][0]
        if before.kind not in {'image','video'} or after.kind not in {'image','video'}:return []
        cache=self.owner._video_block_frames.get(self.owner.video_preview_key(),{})
        left=cache.get(str(before.render_group),{}).get('last_frame') or before.preview_path
        right=cache.get(str(after.render_group),{}).get('first_frame') or after.preview_path
        return [left,right]

    def paintEvent(self,event):
        from PySide6.QtGui import QPixmap
        painter=QPainter(self);painter.fillRect(self.rect(),QColor('#0c1a20'))
        for index,path in enumerate(self.edge_paths()):
            image=QPixmap(path)
            if image.isNull():continue
            area=QRectF(index*self.width()/2,0,self.width()/2,self.height())
            painter.drawPixmap(area.toRect(),image.scaled(area.size().toSize(),Qt.AspectRatioMode.KeepAspectRatioByExpanding,Qt.TransformationMode.SmoothTransformation))
            painter.fillRect(area,QColor(0,0,0,90))
        setting = self.owner.extension_transition(self.group)
        mode = setting['blend']
        draw_blend_curves(painter,QRectF(5,5,max(1,self.width()-10),max(1,self.height()-10)),mode)
        outgoing, incoming = self.reference_counts
        metrics = painter.fontMetrics()
        labels = (f'{outgoing}f', f'{incoming}f')
        widths = [metrics.horizontalAdvance(text) + 8 for text in labels]
        height = metrics.height() + 2
        if sum(widths) + 6 <= self.width():
            for text, width, x, color in (
                    (labels[0], widths[0], 2, '#f0b276'),
                    (labels[1], widths[1], self.width() - widths[1] - 2, '#85ddd1')):
                badge = QRectF(x, 1, width, height)
                painter.fillRect(badge, QColor(0, 0, 0, 175))
                painter.setPen(QColor(color))
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)
        elif outgoing + incoming:
            text = f'{outgoing + incoming}f'
            width = metrics.horizontalAdvance(text) + 4
            if width <= self.width():
                badge = QRectF((self.width() - width) / 2, 1, width, height)
                painter.fillRect(badge, QColor(0, 0, 0, 175))
                painter.setPen(QColor('#d3e6e8'))
                painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, text)

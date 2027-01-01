"""Timeline brackets for independently rendered video blocks."""

from .menu_strings import MENU_TEXT, BLEND_CONTROL, SIDES
from PySide6.QtCore import Qt, QRectF, QSize, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QApplication, QWidget, QMenu, QToolButton, QSpinBox, QHBoxLayout)

from .blend_timing import DEFAULT_SECONDS, FPS


def preview_bounds(card,viewport):
    from PySide6.QtCore import QPoint
    preview=card.preview;point=preview.mapTo(viewport,QPoint(0,0));pixmap=preview.pixmap()
    height=min(preview.height(),pixmap.height()) if pixmap and not pixmap.isNull() else preview.height()
    top=point.y()+(preview.height()-height)//2
    return top,top+height


from .render_groups import REFERENCE_REVIEW_NOTE, reference_review_applies


class ExtensionBrackets(QWidget):
    def __init__(self, owner):
        super().__init__()
        self.owner=owner
        self.track_scale = 1
        self.rows = {}
        self.lanes = 1
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFixedHeight(28)
        self.setMouseTracking(True)
        self.group_resize = None
        self.group_drag = None
        self.slide = None
        self.delete_button = QToolButton(self)
        self.delete_button.setText('×')
        self.delete_button.setAccessibleName('Delete timeline group')
        self.delete_button.setToolTip('Delete this entire timeline group')
        self.delete_button.clicked.connect(lambda: self.owner.timeline_groups.delete(self.hover_group))
        self.delete_button.hide()
        self.link_buttons = {}
        self.hover_group = None
        self.setToolTip('Slide groups to blend. Drag the dotted grip to reorder or the right edge to resize.')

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
        # The divider can sit at either edge. Both bars still cover the
        # same shared frames, regardless of which card displays them.
        shift = 0
        for i, (key, left, right) in enumerate(result):
            box = self.owner._extension_boxes.get(key)
            if i and box:
                start, width = box.display_span()
                if box.count.drag and box.count.forward:
                    result[i-1][1] += width - box.span_width
                result[i-1][2] = start + width - 1 + shift
                result[i][1] = start + shift
                shift += start - box.origin
                result[i][2] += shift
        return result

    def update_tracks(self):
        # Usually two lanes suffice. A very short middle clip can be
        # completely covered by the adjacent joins, requiring another lane.
        ends = []
        self.rows = {}
        for key, left, right in self.spans():
            row = next((i for i, end in enumerate(ends) if end < left), len(ends))
            if row == len(ends):
                ends.append(right)
            else:
                ends[row] = right
            self.rows[key] = row
        self.lanes = max(1, len(ends))
        self.setFixedHeight(round((24*self.lanes if self.lanes > 1 else 28) * self.track_scale))
        self.update()

    def track_y(self, group):
        return round(self.rows.get(group, 0)*self.height()/self.lanes)

    def contains(self, group, left, right, point):
        return (left <= point.x() < right+1 and
                0 <= point.y()-self.track_y(group) < self.height()/self.lanes)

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
            button.setGeometry(max(0, left, end-55), self.track_y(group), 20, 20)
            button.show()
        for group in self.link_buttons.keys() - visible:
            self.link_buttons.pop(group).deleteLater()

    def open_source(self, group):
        link = self.owner.linked_group(group)
        if link:
            self.owner.open_library_project(project_id=link['id'], reveal=True)

    def duration_text(self, group):
        from .studio_ui import timeline_frames
        frames = round(self.owner.render_group_duration(group) * 24)
        if timeline_frames(self.owner):
            return f'{frames}f'
        return f'{frames / 24:.6f}'.rstrip('0').rstrip('.') + ' s'

    def attached_video(self, group):
        options = self.owner.render_group_options.get(str(group), {})
        return (options.get('clip') or {}).get('path')

    def contextMenuEvent(self, event):
        group = next((key for key, left, right in self.spans() if self.contains(key, left, right, event.pos())), None)
        if group is None:
            return
        self.owner.select_timeline_group(group)
        self.owner.select_render_group(group)
        from .timeline_menus import group_menu
        menu = group_menu(self, group)
        menu.exec(event.globalPos())
        menu.deleteLater()

    def leaveEvent(self, event):
        self.delete_button.hide()
        super().leaveEvent(event)

    def grip(self, group, left, right, x):
        if right - x < 10:
            return 'resize'
        if x - left < 11 and group in self.owner._extension_boxes:
            return 'in'
        if right-left >= 42 and 12 <= x-left < 28:
            return 'reorder'
        return 'slide'

    def move_slide(self, event):
        drag = self.slide
        delta = event.globalPosition().x() - drag['x']
        if drag['target'] is None:
            if abs(delta) < QApplication.startDragDistance():
                return
            groups = list(self.owner.render_groups())
            if drag['group'] not in groups:
                return
            index = groups.index(drag['group'])
            boxes = self.owner._extension_boxes
            box = boxes.get(drag['group'])
            # A leading clip can be pushed into the next clip. For a middle
            # group, prefer its existing incoming overlap when sliding apart.
            forward = (not drag['incoming'] and index+1 < len(groups) and
                       (index == 0 or (delta > 0 and box and not box.frames)))
            if forward:
                box = boxes.get(groups[index+1])
            if not box or not box.isEnabled() or self.owner.ai_busy or self.owner.linked_group(drag['group']):
                return
            drag['target'] = box
            box.count.begin(drag['x'], forward=forward)
            self.delete_button.hide()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        box = drag['target']
        if box is self.owner._extension_boxes.get(box.group):
            box.count.slide_by(delta)

    def group_target(self, point):
        spans = self.spans()
        hit = next((i for i, span in enumerate(spans) if self.contains(*span, point)), None)
        if hit is None:
            slot = next((i for i, (_, left, right) in enumerate(spans)
                         if point.x() < (left + right) / 2), len(spans))
        else:
            _, left, right = spans[hit]
            slot = hit + int(point.x() >= (left + right) / 2)
        return spans[slot][0] if slot < len(spans) else None

    def mouseMoveEvent(self, event):
        if self.slide is not None:
            self.move_slide(event)
            event.accept()
            return
        if self.group_drag is not None:
            drag = self.group_drag
            if drag['active'] or abs(event.globalPosition().x()-drag['x']) >= QApplication.startDragDistance():
                drag['active'] = True
                drag['before'] = self.group_target(event.position())
                row = next((i for i, s in enumerate(self.owner.segments) if s.render_group == drag['before']),
                           len(self.owner.segments))
                self.owner.timeline.show_slot(row, 'Move group', after=drag['before'] is None)
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.update()
            event.accept();return
        if self.group_resize is not None:
            resize=self.group_resize
            delta = (event.globalPosition().x() - resize['origin']) / resize['scale']
            self.owner.requested_length.setValue(max(1, round((resize['duration'] + delta) * 24)) / 24)
            self.restore_resize_scroll(resize)
            from .studio_ui import h3_snap_enabled
            group = self.owner._active_render_group
            if h3_snap_enabled(self.owner, group):
                end = next((right for key, left, right in self.spans() if key == group), None)
                frames = round(self.owner.render_group_duration(group) * 24)
                if end is not None and frames % 17 == 5:
                    self.owner.studio.snap_guide.place(self, end, frames, f'{frames}f')
            QTimer.singleShot(0,lambda:self.restore_resize_scroll(resize))
            event.accept()
            return
        groups = list(self.owner.render_groups())
        for group, left, right in self.spans():
            if self.contains(group, left, right, event.position()):
                self.hover_group = group
                self.delete_button.setGeometry(max(0, min(right, self.width())-33), self.track_y(group), 20, 20)
                self.delete_button.setVisible(right-left >= 65)
                grip = self.grip(group, left, right, event.position().x())
                edge = grip in ('resize', 'in')
                self.setCursor(Qt.CursorShape.SizeHorCursor if edge else Qt.CursorShape.OpenHandCursor)
                details = [self.owner.render_group_options.get(str(group), {}).get('groupName') or f'Group {groups.index(group)+1}', self.duration_text(group)]
                if self.attached_video(group):
                    details.append('Video attached')
                if reference_review_applies(self.owner, group):
                    details.append(REFERENCE_REVIEW_NOTE)
                hint = {'resize': 'Resize group duration', 'in': 'Drag to change the overlap',
                        'reorder': 'Drag to reorder groups', 'slide': 'Slide over a neighbour to blend'}
                self.setToolTip(' · '.join([*details, hint[grip]]))
                break
        else:
            self.delete_button.hide()
            self.unsetCursor()
            self.setToolTip('Select a render group')
        super().mouseMoveEvent(event)

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            for group,left,right in self.spans():
                if self.contains(group, left, right, event.position()):
                    row=next(i for i,s in enumerate(self.owner.segments) if s.render_group==group)
                    scroll=self.owner.timeline.horizontalScrollBar().value()
                    modifiers=event.modifiers()
                    self.owner.select_timeline_group(group,modifiers,row)
                    self.setFocus()
                    if modifiers & (Qt.KeyboardModifier.ControlModifier|Qt.KeyboardModifier.ShiftModifier):
                        event.accept();return
                    grip = self.grip(group, left, right, event.position().x())
                    if grip == 'resize' and not self.owner.ai_busy and not self.owner.linked_group(group):
                        self.owner.keep_timeline_scale()
                        self.group_resize = dict(origin=event.globalPosition().x(),duration=self.owner.render_group_duration(group),
                                             scale=max(.1,self.owner.pixels_per_second),scroll=scroll)
                        self.restore_resize_scroll(self.group_resize)
                        resize=self.group_resize
                        QTimer.singleShot(0,lambda:self.restore_resize_scroll(resize))
                        self.grabMouse()
                    elif grip != 'reorder' and self.owner._extension_boxes:
                        self.slide = dict(group=group, x=event.globalPosition().x(), target=None, incoming=grip == 'in')
                        self.grabMouse()
                    else:
                        self.group_drag = dict(group=group,x=event.globalPosition().x(),active=False,before=group,
                                               order=list(self.owner.render_groups()))
                        self.grabMouse()
                    event.accept();return
        super().mousePressEvent(event)

    def restore_resize_scroll(self,resize):
        if self.group_resize is resize:
            self.owner.timeline.horizontalScrollBar().setValue(resize['scroll'])

    def mouseReleaseEvent(self, event):
        if self.slide is not None and event.button() == Qt.MouseButton.LeftButton:
            box = self.slide['target']
            self.slide = None
            self.releaseMouse()
            self.unsetCursor()
            if box is not None:
                if self.owner._extension_boxes.get(box.group) is box:
                    box.count.finish()
            elif self.owner.grouped_sequence.enabled:
                self.owner.seek_timeline_point(event.globalPosition().toPoint())
            event.accept()
            return
        if self.group_drag is not None and event.button() == Qt.MouseButton.LeftButton:
            drag=self.group_drag;self.group_drag=None;self.releaseMouse();self.unsetCursor();self.update()
            if drag['active']:
                self.owner.timeline._clear_drop_state()
                if drag['order'] == list(self.owner.render_groups()):
                    self.owner.timeline_groups.reorder(drag['group'], self.group_target(event.position()))
            elif self.owner.grouped_sequence.enabled:
                self.owner.seek_timeline_point(event.globalPosition().toPoint())
            event.accept();return
        if self.group_resize is not None and event.button() == Qt.MouseButton.LeftButton:
            self.restore_resize_scroll(self.group_resize)
            self.group_resize = None
            self.owner.studio.snap_guide.hide()
            self.releaseMouse()
            event.accept()
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(),QColor('#171f24'))
        scale = self.track_scale
        selected_groups=self.owner.timeline_selected_groups()
        groups = list(self.owner.render_groups())
        spans = self.spans()
        self.position_links(spans)
        for group,left,right in spans:
            if right<0 or left>self.width():continue
            painter.save()
            painter.translate(0, self.track_y(group))
            painter.scale(1, scale)
            painter.setClipRect(QRectF(left, 0, max(1,right-left+1), 24 if self.lanes>1 else 28))
            active=group in selected_groups
            linked = self.owner.linked_group(group)
            color = QColor('#969696' if linked else '#9bdacb' if active else '#638f9e')
            panel = getattr(self.owner, 'render_queue_panel', None)
            tag_color = None
            if panel is not None:
                status = self.owner.timeline_group_status(self.owner.current_project_id, group)
                tag_color = panel.status_colors.get(status.casefold())
            stacked = self.lanes > 1
            if stacked:
                accent = lane_color(self.rows[group])
                color = QColor(tag_color) if tag_color else accent
                fill = color.darker(350 if active else 510)
                area = QRectF(left+.5, 1.5, max(0,right-left), 21)
                painter.setPen(QPen(color if active else color.darker(145), 1))
                painter.setBrush(fill)
                painter.drawRoundedRect(area, 3, 3)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                # Emphasize the same columns on *both* tracks.
                index = groups.index(group)
                for incoming in groups[max(1,index):index+2]:
                    box = self.owner._extension_boxes.get(incoming)
                    if box:
                        start, width = box.display_span()
                        shade = QColor(accent)
                        shade.setAlpha(90)
                        painter.fillRect(QRectF(start, 2, width, 20), shade)
                painter.setPen(QPen(accent, 2))
                painter.drawLine(left+1, 4, left+1, 20)
                painter.drawLine(right-1, 4, right-1, 20)
                painter.setPen(QColor('#ffffff') if active else accent.lighter(115))
            else:
                if tag_color:
                    color = QColor(tag_color)
                    painter.fillRect(QRectF(left+3, 0, right-left-6, 27), color.darker(240))
                if active:
                    tint=QColor('#58cbe8');tint.setAlpha(52)
                    painter.fillRect(QRectF(left+3,0,right-left-6,28),tint)
                    color=QColor('#7ce5ff')
                painter.setPen(QPen(color,2.5 if active else 1))
                left+=3;right-=3
                painter.drawLine(left,25,left,9);painter.drawLine(left,9,right,9);painter.drawLine(right,9,right,25)
                if right - left > 16:
                    painter.drawLine(right-3,13,right-3,22)
                left-=3;right+=3
            group_label = self.owner.render_group_options.get(str(group), {}).get('groupName') or f'Group {groups.index(group)+1}'
            if reference_review_applies(self.owner, group):
                group_label = '⚑ ' + group_label
            link = self.owner.render_group_options.get(str(group), {}).get('projectLink', {})
            title = f'{group_label} · {self.duration_text(group)}' + (' · Linked (read-only)' if link else '')
            visible_left = max(0, left + (25 if right-left >= 42 else 0))
            visible_right = min(self.width(), right-8)
            if linked:
                visible_right = max(visible_left, visible_right-55)
            available = max(0, visible_right-visible_left-12)
            attached = self.attached_video(group)
            icon_size = min(round(16 * scale), available) if attached else 0
            icon_space = icon_size + 3 if icon_size else 0
            available = max(0, available - icon_space)
            metrics = painter.fontMetrics()
            label = title if metrics.horizontalAdvance(title) <= available else group_label
            label = metrics.elidedText(label, Qt.TextElideMode.ElideRight, available)
            width=painter.fontMetrics().horizontalAdvance(label)+10+icon_space
            rect=QRectF((visible_left+visible_right-width)/2,0,width,19)
            if stacked:
                rect.translate(0, 2.5)
            else:
                painter.fillRect(rect, QColor('#24515f') if active else color.darker(240) if tag_color else QColor('#171f24'))
            if tag_color:
                painter.setPen(QColor('#e2ebf1'))
            if icon_size:
                from .render_widgets import metric_image
                image = metric_image('video')
                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawPixmap(QRectF(rect.left()+5, rect.top()+1.5, icon_size, 16), image, QRectF(image.rect()))
            painter.drawText(rect.adjusted(icon_space, 0, 0, 0),Qt.AlignmentFlag.AlignCenter,label)
            # Match the visible grips to the upper track hit targets.
            painter.setPen(QPen(color.lighter(135), 1.5))
            if right-left > 22:
                for x in (right-5, right-8):
                    painter.drawLine(x, 7, x, 17)
                if group in self.owner._extension_boxes:
                    for x in (left+5, left+8):
                        painter.drawLine(x, 7, x, 17)
            if right-left >= 42:
                painter.setPen(QPen(color.lighter(130), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                for x in (left+17, left+21):
                    for y in (8,12,16):
                        painter.drawPoint(x,y)
            painter.restore()

        if self.group_drag and self.group_drag['active']:
            spans=self.spans();before=self.group_drag['before']
            x=next((left for key,left,right in spans if key==before),spans[-1][2] if spans else 0)
            painter.setPen(QPen(QColor('#72dce2'),3));painter.drawLine(round(x),0,round(x),self.height())


def blend_type_icon(mode):
    from PySide6.QtGui import QIcon,QPixmap
    image=QPixmap(28,22);image.fill(Qt.GlobalColor.transparent)
    painter=QPainter(image)
    draw_blend_curves(painter,QRectF(2,2,24,18),mode)
    painter.end()
    return QIcon(image)


def blend_amount(alpha, mode):
    if mode == 'cut':
        return float(alpha >= .5)
    if mode == 'filmic_crossfade':
        return alpha ** (1/2.2)
    if mode == 'perceptual_crossfade':
        return alpha*alpha*(3-2*alpha)
    return alpha


def draw_blend_curves(painter,rect,mode,rows=(0,1)):
    from PySide6.QtGui import QPainterPath
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for incoming,row in enumerate(rows):
        color = lane_color(row)
        path=QPainterPath()
        for step in range(41):
            alpha=step/40
            value=blend_amount(alpha, mode)
            if not incoming:value=1-value
            x=rect.left()+alpha*rect.width();y=rect.bottom()-value*rect.height()
            if step:path.lineTo(x,y)
            else:path.moveTo(x,y)
        painter.setPen(QPen(QColor(color),2));painter.drawPath(path)


def lane_color(row):
    return QColor(('#f0b276', '#85ddd1', '#b5abf5')[row % 3])


class OverlapBand(QWidget):
    """Show both groups across their shared frames without intercepting card clicks."""
    rows = (0, 1)
    mode = 'linear_blend'

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, event):
        from PySide6.QtGui import QPainterPath
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        # Both groups extend across the entire band. Their envelopes show
        # the selected transition, independent of the encoding split.
        painter.fillRect(self.rect(), QColor(10, 19, 25, 166))
        for incoming, row in enumerate(self.rows):
            color = lane_color(row)
            path = QPainterPath()
            path.moveTo(0, h)
            for step in range(49):
                t = step / 48
                amount = blend_amount(t, self.mode)
                path.lineTo(t*w, (1-amount if incoming else amount)*h)
            path.lineTo(w, h)
            color.setAlpha(90)
            painter.fillPath(path, color)
        draw_blend_curves(painter, QRectF(0, 1, w, h-2), self.mode, self.rows)
        for x, row in ((0,self.rows[1]),(w-1,self.rows[0])):
            painter.setPen(QPen(lane_color(row), 2))
            painter.drawLine(x, 0, x, h)


class FrameCount(QToolButton):
    """Slide the start of the overlap, keeping the preceding Out fixed."""
    drag = None

    def begin(self, x, *, forward=False):
        self.forward = forward
        box = self.parentWidget()
        self.drag = (x, box.frames, box.first, box.maximum_frames(), max(.001, box.owner.pixels_per_second))
        self.preview = None

    def slide_by(self, delta):
        _, count, first, maximum, scale = self.drag
        from .studio_ui import snap
        box = self.parentWidget()
        edge = first + count if self.forward else first
        snapped = round(snap(box.owner, edge / FPS + delta / scale, scale) * FPS)
        frames = snapped - first if self.forward else first + count - snapped
        self.preview = max(0, min(maximum, frames))
        box.show_span(*box.display_span(), self.preview)
        box.owner.extension_brackets.update_tracks()

    def finish(self):
        self.drag = None
        if self.preview is not None:
            self.setDown(False)
            self.parentWidget().commit(self.preview)
            return True
        return False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.begin(event.globalPosition().x())
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self.drag is None:
            return super().mouseMoveEvent(event)
        delta = event.globalPosition().x() - self.drag[0]
        if self.preview is not None or abs(delta) >= QApplication.startDragDistance():
            self.slide_by(delta)
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.drag is not None and self.finish():
            event.accept()
            return
        super().mouseReleaseEvent(event)


class BlendControl(QWidget):
    """One frame count and a mode menu over a Sequence-style overlap."""
    names = BLEND_CONTROL

    def __init__(self, owner, group, parent):
        super().__init__(parent)
        self.owner, self.group = owner, group
        self.band = OverlapBand(parent)
        self.destroyed.connect(self.band.deleteLater)
        self.snap_boundaries = ()
        self.first = self.frames = self.origin = self.span_width = 0
        self.setting = owner.extension_transition(group)
        self.count = FrameCount(self)
        self.count.setObjectName('overlapCount')
        self.count.setCursor(Qt.CursorShape.SizeHorCursor)
        self.count.clicked.connect(self.edit_frames)
        self.editor = QSpinBox(self)
        self.editor.setAccessibleName('Overlap frames')
        self.editor.setSuffix('f')
        self.editor.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.editor.setKeyboardTracking(False)
        self.editor.hide()
        self.editor.editingFinished.connect(self.finish_edit)
        self.mode = QToolButton(self)
        self.mode.setAccessibleName('Blend mode')
        self.mode.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.menu = QMenu(self.mode)
        self.mode.setMenu(self.menu)
        self.icons = {mode: blend_type_icon(mode) for mode in self.names}
        self.menu.aboutToShow.connect(self.populate_menu)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        for button in (self.count, self.editor, self.mode):
            row.addWidget(button)
        self.setStyleSheet("""
            QToolButton, QSpinBox { background:rgba(12,21,31,240); color:#edf3fa;
                border:1px solid #52616c; border-radius:4px; padding:1px 5px; margin:0; }
            QToolButton#overlapCount {color:#f5cd89; border-color:#976e39; font-weight:bold}
            QToolButton:hover, QToolButton:focus, QSpinBox:focus {background:#25394a; border-color:#f5cd89}
            QToolButton:disabled {color:#91a0ac}
        """)
        self.hide()

    def maximum_frames(self):
        groups = self.owner.render_groups()
        keys = list(groups)
        index = keys.index(self.group)
        def length(key):
            opts = self.owner.render_group_options.get(str(key), {})
            clip = opts.get('clip') or {}
            return self.owner.grouped_sequence.clip_length(key, groups[key], clip)
        return round(min(length(keys[index-1]), length(self.group)) * FPS)

    def place(self, x, top, width, height, first, frames, setting):
        self.first, self.frames, self.setting = first, frames, setting
        self.top, self.band_height = top, height
        self.span_width = max(1, width) if frames else 0
        self.snap_boundaries = (first / FPS, (first + frames) / FPS) if frames else ()
        mode = setting['blend']
        self.band.mode = mode
        self.mode.setIcon(self.icons[mode])
        self.mode.setText(self.names[mode])
        self.mode.setToolTip(self.names[mode] + ' · Change blend mode or side')
        self.update_duration_label()
        self.scroll_to(x)

    def scroll_to(self, x):
        self.origin = x
        if hasattr(self, 'top') and self.count.drag is None:
            self.show_span(x, self.span_width, self.frames)

    def display_span(self):
        if self.count.drag is not None and self.count.preview is not None:
            width = round(self.count.preview * self.count.drag[-1] / FPS)
            if self.count.forward:
                return self.origin, width
            return self.origin + self.span_width - width, width
        return self.origin, self.span_width

    def show_span(self, x, width, frames):
        viewport = self.parentWidget().width()
        if self.count.drag is None and (x >= viewport or x + max(1, width) <= 0):
            self.hide()
            return
        self.band.mode = 'perceptual_crossfade' if frames and self.setting['blend'] == 'cut' else self.setting['blend']
        self.band.setGeometry(x, self.top, max(1, width), self.band_height)
        self.band.setVisible(frames > 0)
        self.band.raise_()
        self.count.setText(f'{frames}f overlap' if self.group_width > 260 and frames else f'{frames}f')
        self.count.setAccessibleName(f'Overlap {frames} frames')
        h = max(20, self.count.fontMetrics().height() + 7)
        for control in (self.count, self.editor, self.mode):
            control.setFixedHeight(h)
        self.mode.setIconSize(QSize(h-4, h-7))
        self.mode.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.count.setFixedWidth(self.count.fontMetrics().horizontalAdvance(self.count.text()) + 15)
        self.editor.setFixedWidth(self.editor.fontMetrics().horizontalAdvance('0000f') + 16)
        space = min(viewport - max(0, x), self.group_width)
        if self.count.width() + self.mode.sizeHint().width() + 6 > space:
            self.mode.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        w = (self.count.width() if self.editor.isHidden() else self.editor.width()) + self.mode.sizeHint().width() + 2
        offset = width + 5 if width + w + 8 <= space else 3
        if self.setting['side'] == 'source' and x >= w + 5:
            offset = -w-5
        self.setGeometry(max(0, min(x + offset, viewport - w)), self.top + 3, w, h)
        self.show()
        self.raise_()

    def hideEvent(self, event):
        self.band.hide()
        super().hideEvent(event)

    def update_duration_label(self):
        end = self.first + self.frames - 1
        bounds = f'Frames {self.first}–{end}' if self.frames else 'No overlap'
        self.count.setToolTip(f'{bounds} · {self.frames/FPS:.3f} s\nDrag left to increase overlap, right to shorten. Click to enter frames.')

    def edit_frames(self):
        self.editor.setRange(0, self.maximum_frames())
        self.editor.setValue(self.frames)
        self.count.hide()
        self.editor.show()
        self.scroll_to(self.origin)
        self.editor.setFocus()
        self.editor.selectAll()

    def finish_edit(self):
        if self.editor.isHidden():
            return
        value = self.editor.value()
        self.editor.hide()
        self.count.show()
        self.commit(value)

    def commit(self, frames, mode=None):
        if not self.isEnabled():
            return
        mode = mode or self.setting['blend']
        if frames and mode == 'cut':
            mode = 'perceptual_crossfade'
        if not frames:
            mode = 'cut'
        if frames == self.frames and mode == self.setting['blend']:
            self.scroll_to(self.origin)
            self.owner.extension_brackets.update()
            return
        previous = self.owner.render_group_options.get(str(self.group), {}).get('blendLength')
        duration = frames / FPS if frames else previous or DEFAULT_SECONDS
        self.owner.set_extension_transition(self.group, duration, mode)
        self.owner.update_timeline_layout(geometry_only=True, keep_scroll=True)

    def choose_mode(self, mode):
        saved = self.owner.render_group_options.get(str(self.group), {}).get('blendLength')
        frames = self.frames or round((saved or DEFAULT_SECONDS) * FPS)
        self.commit(0 if mode == 'cut' else min(frames, self.maximum_frames()), mode)

    def populate_menu(self):
        self.menu.clear()
        self.menu.addAction(MENU_TEXT['blendcontrol_edit_overlap_frames'], self.edit_frames)
        self.menu.addSeparator()
        for mode, label in self.names.items():
            action = self.menu.addAction(self.icons[mode], label)
            action.setCheckable(True)
            action.setChecked(self.setting['blend'] == mode)
            action.triggered.connect(lambda _, value=mode: self.choose_mode(value))
        self.menu.addSeparator()
        for side, label in SIDES.items():
            action = self.menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.setting['side'] == side)
            action.triggered.connect(lambda _, value=side: self.owner.set_extension_side(self.group, value))

    def contextMenuEvent(self, event):
        self.menu.popup(event.globalPos())

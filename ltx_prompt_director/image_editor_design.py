"""Reference-led, nonmodal Flux image editor presentation."""
from pathlib import Path
from math import gcd
from PySide6.QtCore import Qt,QSize,QRectF,Signal,QSignalBlocker
from PySide6.QtGui import QIcon,QPixmap,QImage,QPainter,QColor,QPen
from PySide6.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,
    QPushButton,QToolButton,QSpinBox,QDoubleSpinBox,QSlider,QCheckBox,QComboBox,QTextEdit,
    QApplication,QSizePolicy,QLineEdit)
from .director_controls import ActionButton, DirectorComboBox
from .markdown_editor import MarkdownEdit
from .spellcheck import install_spellcheck
from .diff_review import ParagraphDiffReview


def icon(index):
    sheet=QPixmap(str(Path(__file__).parent/'assets/image-editor-tools.png'))
    tile=sheet.copy(index%8*96,index//8*96,96,96);result=QIcon(tile)
    active=tile.copy();painter=QPainter(active);painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn);painter.fillRect(active.rect(),QColor('#4b9eff'));painter.end()
    result.addPixmap(active,QIcon.Mode.Normal,QIcon.State.On);return result


class ReferenceDrop(ActionButton):
    fileDropped=Signal(str)
    def __init__(self, multiple=False):
        self.multiple = multiple
        super().__init__('Click or drag reference image');self.setAcceptDrops(True)
        self.setStyleSheet(self.styleSheet() + 'QPushButton#referenceDrop {border:1px dashed #617080;background:#252d38;color:#aebaca} QPushButton#referenceDrop:focus {border:2px solid #5b8bf8}')
        self.setObjectName('referenceDrop');self.setMinimumHeight(34);self.setIcon(icon(11));self.setIconSize(QSize(28,28))
        self.clicked.connect(self.pick)
    def pick(self):
        from .file_dialogs import choose_files
        title = 'Reference pictures' if self.multiple else 'Reference image'
        for path in choose_files(self, title, '', 'Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)', multiple=self.multiple):
            self.fileDropped.emit(path)
    def dragEnterEvent(self,event):
        if event.mimeData().hasUrls() and any(u.isLocalFile() for u in event.mimeData().urls()):event.acceptProposedAction()
    def dropEvent(self,event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.fileDropped.emit(url.toLocalFile())
                event.acceptProposedAction()
                if not self.multiple:
                    break


def sidebar_image_icon():
    pixmap=QPixmap(22,22);pixmap.fill(Qt.transparent)
    painter=QPainter(pixmap);painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(QPen(QColor('#9c7af1'),1.6))
    painter.drawRoundedRect(QRectF(2,2,18,18),3,3)
    painter.drawEllipse(QRectF(5,5,4,4))
    painter.drawLine(4,17,11,10);painter.drawLine(11,10,18,17)
    painter.end()
    return pixmap


def button(text,slot=None,index=None,*,role='normal'):
    b=ActionButton(text, compact=True, role=role)
    if index is not None:b.setIcon(icon(index));b.setIconSize(QSize(16,16))
    if slot:b.clicked.connect(slot)
    return b


class ToggleSwitch(QCheckBox):
    """Compact switch with the standard Qt checkbox state and keyboard handling."""
    def sizeHint(self):
        return QSize(36+self.fontMetrics().horizontalAdvance(self.text()),22)

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self,position):
        return self.rect().contains(position)

    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing)
        y=(self.height()-16)/2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#7957d9' if self.isChecked() else '#3a4555'))
        painter.drawRoundedRect(QRectF(0,y,29,16),8,8)
        painter.setBrush(QColor('#f5f6fa' if self.isEnabled() else '#9298a3'))
        painter.drawEllipse(QRectF(15 if self.isChecked() else 2,y+2,12,12))
        painter.setPen(QColor('#e5e8ed' if self.isEnabled() else '#939ba8'))
        painter.drawText(self.rect().adjusted(35,0,0,0),Qt.AlignVCenter|Qt.AlignLeft,self.text())
        if self.hasFocus():
            painter.setPen(QPen(QColor('#9875ff'),1,Qt.DotLine));painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect().adjusted(0,1,-1,-1)),3,3)
        painter.end()


class TriggerChips(QWidget):
    """Read-only wrapping tags with the same text interface used by refinement."""
    def __init__(self,text=''):
        super().__init__();self.text='';self.last_width=-1
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
        self.rows=QVBoxLayout(self);self.rows.setContentsMargins(0,0,0,0);self.rows.setSpacing(4)
        self.setPlainText(text)

    def setPlainText(self,text):
        text=str(text)
        if text==self.text and self.last_width>=0:return
        self.text=text;self.reflow()

    def toPlainText(self):return self.text

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.width()!=self.last_width:self.reflow()

    def reflow(self):
        width=max(120,self.width() if self.isVisible() else 310)
        self.last_width=self.width()
        while self.rows.count():
            item=self.rows.takeAt(0);widget=item.widget()
            if widget:widget.hide();widget.deleteLater()
        terms=[term.strip() for term in self.text.split(',') if term.strip()]
        if not terms:
            hint=QLabel('No active triggers');hint.setObjectName('muted');self.rows.addWidget(hint);return
        row=None;used=0
        for term in terms:
            label=QLabel(self);label.setObjectName('triggerChip');label.setTextFormat(Qt.PlainText)
            label.setStyleSheet('QLabel#triggerChip{background:#2b3542;color:#e4e8ed;border:1px solid #4a586b;border-radius:10px;padding:2px 7px;font-size:12px}')
            label.setTextInteractionFlags(Qt.TextSelectableByMouse);label.ensurePolished()
            available=max(40,width-20)
            label.setText(label.fontMetrics().elidedText(term,Qt.ElideRight,available))
            label.setToolTip(term)
            size=min(width,max(label.sizeHint().width()+3,label.fontMetrics().horizontalAdvance(label.text())+20))
            label.setFixedWidth(size)
            if row is None or used+size+4>width:
                line=QWidget();row=QHBoxLayout(line);row.setContentsMargins(0,0,0,0);row.setSpacing(4)
                self.rows.addWidget(line);used=0
            if row.count() and row.itemAt(row.count()-1).spacerItem():row.takeAt(row.count()-1)
            row.addWidget(label);used+=size+4;row.addStretch()


def section(parent,title,index):
    frame=QFrame();frame.setObjectName('editorSection')
    outer=QVBoxLayout(frame);outer.setContentsMargins(9,7,9,8);outer.setSpacing(5)
    body=QWidget();body_layout=QVBoxLayout(body)
    body_layout.setContentsMargins(0,0,0,0);body_layout.setSpacing(5)
    if title:
        heading=QLabel(title.upper());heading.setObjectName('sectionHeading')
        outer.addWidget(heading)
    outer.addWidget(body);parent.addWidget(frame)
    return body_layout


def parameter_row(title,slider,readout):
    box=QWidget();layout=QVBoxLayout(box);layout.setContentsMargins(0,0,0,0);layout.setSpacing(2)
    header=QHBoxLayout();header.setContentsMargins(0,0,0,0)
    label=QLabel(title);label.setObjectName('muted');header.addWidget(label,1);header.addWidget(readout)
    layout.addLayout(header);layout.addWidget(slider)
    return box


def labeled(label,widget):
    w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(0,0,0,0);l.setSpacing(2);t=QLabel(label);t.setObjectName('muted');l.addWidget(t);l.addWidget(widget);return w


def build(d):
    from .image_mask import EditorPreview
    from .canvas_selector import CanvasSelector
    from .canvas_selector import ValueBarSlider
    from .local_generation import load_profile
    d.setWindowModality(Qt.WindowModality.NonModal);d.setModal(False)
    family = {'pony': 'Pony Realism', 'h3_image': 'MiniMax H3-Image'}.get(d.edit_profile.get('image_variant'), 'Flux')
    d.setWindowTitle((f'Edit Image with {family}' if d.mode=='edit' else 'Upscale Image with AI')+' — Prompt Director')
    screen=d.screen().availableGeometry();d.resize(min(1480,round(screen.width()*.92)),min(1010,round(screen.height()*.90)))
    d.setMinimumSize(850,580)
    d.content.setStyleSheet('''
    QWidget#editorContent{background:#12171d;color:#dce2e9;}
    QWidget#editorContent QWidget{color:#dce2e9;font-size:13px;}
    QWidget#editorContent QLabel{background:transparent;border:0;}
    QWidget#editorContent QLabel#muted{color:#96a2af;}
    QFrame#editorSection{background:#1d232c;border:0;border-bottom:1px solid #373f4d;}
    QLabel#triggerChip{background:#2b3542;border:1px solid #4a586b;border-radius:9px;padding:2px 7px;}
    QLabel#sectionHeading{background:transparent;border:0;font-size:13px;font-weight:700;padding:1px 0;}
    QWidget#editorContent QPushButton,QWidget#editorContent QToolButton{background:#2b333e;border:1px solid #4a5665;border-radius:4px;padding:2px 6px;}
    QWidget#editorContent QPushButton#cropRatio:checked{background:#36314e;border:1px solid #9279ef;color:#f1ebff;}
    QWidget#editorContent QPushButton:hover,QWidget#editorContent QToolButton:hover{background:#354354;border-color:#6b879e;}
    QWidget#editorContent QPushButton:disabled{color:#697482;border-color:#333c48;}
    QWidget#editorContent QLineEdit,QWidget#editorContent QAbstractSpinBox,QWidget#editorContent QComboBox,QWidget#editorContent QTextEdit,QWidget#editorContent QPlainTextEdit{background:#171d24;border:1px solid #45505e;border-radius:4px;padding:2px 4px;selection-background-color:#345ead;}
    QWidget#editorContent QTextEdit{font-size:13px;background:#232b37;border:1px solid #9372ee;border-radius:6px;}
    QWidget#editorContent QSlider::groove:horizontal{height:6px;background:#394454;border-radius:3px;}
    QWidget#editorContent QSlider::sub-page:horizontal{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #5c6fe7,stop:1 #9b62e9);border-radius:3px;}
    QWidget#editorContent QSlider::handle:horizontal{width:13px;margin:-4px 0;background:#f4f4fa;border:2px solid #9467f0;border-radius:7px;}
    QWidget#editorContent QPushButton#refineImage{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #5768df,stop:1 #9858e5);border:1px solid #a56df0;font-weight:700;color:white;}
    QWidget#editorContent QPushButton#refineImage:disabled{background:#353446;color:#9995aa;}
    QWidget#editorContent QPushButton#referenceDrop{border:1px dashed #617080;background:#252d38;color:#aebaca;}
    ''')
    root=d.body
    top = d.add_top_rail(family if d.mode == 'edit' else f'{d.upscale_factor}× upscale', 'Loading image…')
    d.file_label, d.source_label = top.title, top.detail
    d.preview=EditorPreview();d.preview.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
    top.add_action('100%', lambda: d.preview.set_zoom(1))
    top.add_action('Fit', d.preview.fit, icon=icon(15))
    top.add_action('−', lambda: d.preview.zoom_by(1/1.2), hint='Zoom out')
    top.add_action('+', lambda: d.preview.zoom_by(1.2), hint='Zoom in')
    d.undo = top.add_action('Undo', d.preview.undo, icon=icon(9))
    d.redo = top.add_action('Redo', d.preview.redo, icon=icon(10))
    top.add_action('Reset', d.reset_all, icon=icon(8))
    main=QHBoxLayout();main.setContentsMargins(0,0,0,0);main.setSpacing(5);root.addLayout(main,1)
    rail = d.add_tool_rail(main, d.set_tool)
    tools = (('Select / Move', 'move', 0), ('Crop', 'crop', 1), ('Inpaint Brush', 'brush', 2),
             ('Eraser', 'eraser', 3), ('Mask Selection', 'selection', 4),
             ('Color Picker', 'picker', 5), ('Zoom', 'zoom', 6))
    for name, key, idx in tools:
        if d.mode == 'edit' or key in ('move', 'crop', 'zoom'):
            rail.add_tool(key, name, icon(idx), selected=key == 'crop')
    rail.add_action('Settings', icon(7), d.owner.open_settings)
    d.tool_buttons = rail.buttons
    center=QVBoxLayout();center.setContentsMargins(0,0,0,0);center.addWidget(d.preview,1)
    zoomrow=QHBoxLayout();zoomrow.addStretch();zoomrow.addWidget(button('−',lambda:d.preview.zoom_by(1/1.2)));d.zoom_label=QLabel('Fit');zoomrow.addWidget(d.zoom_label);zoomrow.addWidget(button('+',lambda:d.preview.zoom_by(1.2)));zoomrow.addWidget(button('Fit to Screen',d.preview.fit,15));zoomrow.addStretch();center.addLayout(zoomrow);main.addLayout(center,1)
    d.sidebar = d.add_right_flyout(main, 'H3-IMAGE EDITOR' if d.h3_image else 'IMAGE EDITOR',
                                    width=390 if d.h3_image else 350, artwork=sidebar_image_icon())
    sl = d.sidebar.body
    crop=section(sl,'',1);d.crop_preset=DirectorComboBox()
    for text,ratio in (('Original',None),('Free',False),('16:9',(16,9)),('1:1',(1,1)),('4:3',(4,3)),('3:2',(3,2)),('9:16',(9,16)),('2:3',(2,3))):d.crop_preset.addItem(text,ratio)
    d.crop_preset.currentIndexChanged.connect(d.preset_changed)
    d.keep_aspect=ToggleSwitch('Maintain Aspect Ratio');d.keep_aspect.setChecked(True);d.keep_aspect.toggled.connect(d.lock_changed)
    crop_top=QHBoxLayout();crop_top.setSpacing(4);crop_top.addWidget(d.keep_aspect,1)
    crop_top.addWidget(button('↻ Reset Crop',d.reset_crop))
    detail=QToolButton();detail.setText('⋯');detail.setCheckable(True);detail.setToolTip('Show precise crop coordinates and additional aspect ratios');crop_top.addWidget(detail)
    crop.addLayout(crop_top)
    ratio_row=QHBoxLayout();ratio_row.setSpacing(4);d.ratio_buttons={}
    for name in ('1:1','16:9','4:3','Original'):
        b=button(name);b.setObjectName('cropRatio');b.setCheckable(True)
        b.clicked.connect(lambda checked=False,name=name:d.choose_crop_ratio(name))
        ratio_row.addWidget(b,1);d.ratio_buttons[name]=b
    crop.addLayout(ratio_row)
    d.crop_preset.currentIndexChanged.connect(d.update_crop_ratio_buttons)
    details=QWidget();extra=QVBoxLayout(details);extra.setContentsMargins(0,0,0,0);extra.setSpacing(4)
    extra.addWidget(labeled('Additional ratios',d.crop_preset))
    grid=QGridLayout();d.fields={}
    for key,row,col,title in (('Width',0,0,'Width'),('Height',0,1,'Height'),('Left',1,0,'Position X'),('Top',1,1,'Position Y')):
        f=QSpinBox();f.setRange(0,100000);f.setSuffix(' px');f.valueChanged.connect(lambda value,k=key:d.numeric_crop(k));d.fields[key]=f;grid.addWidget(labeled(title,f),row,col)
    extra.addLayout(grid);crop.addWidget(details);details.hide();detail.toggled.connect(details.setVisible)
    d.update_crop_ratio_buttons()
    d.mask_controls=[];d.reference_path=''
    if d.mode=='edit':
        if not d.h3_image:
            from .image_lora_picker import ImageLoraPicker
            lora_section=section(sl,'LoRA Picker',12)
            d.lora_picker=ImageLoraPicker(d.owner,d.edit_profile,d.image_library)
            lora_section.addWidget(d.lora_picker)
            d.lora_picker.changed.connect(d.update_trigger_box)
            d.lora_picker.changed.connect(d.sync_buttons)
        mask=section(sl,'Brush & Mask',2);d.mask_mode=DirectorComboBox()
        for text,key in (('Crop','crop'),('Brush','brush'),('Eraser','eraser'),('Select / Move','move'),('Mask Selection','selection'),('Color Picker','picker'),('Zoom','zoom')):d.mask_mode.addItem(text,key)
        d.mask_mode.hide();d.mask_mode.currentIndexChanged.connect(d.mask_tool_changed)
        d.mask_size=QSpinBox();d.mask_size.setRange(1,4096);d.mask_size.setValue(64);d.mask_size.setSuffix(' px')
        d.mask_hardness=QSpinBox();d.mask_hardness.setRange(0,100);d.mask_hardness.setValue(75);d.mask_hardness.setSuffix('%');d.mask_hardness.setToolTip('GIMP-style brush hardness; a solid center and soft falloff.')
        mrow=QHBoxLayout()
        for label,f,maximum in (('Size',d.mask_size,4096),('Hardness',d.mask_hardness,100)):
            col=QVBoxLayout();col.setSpacing(2);read=QHBoxLayout();read.setSpacing(4)
            read.addWidget(QLabel(label),1);f.setFixedWidth(76 if label=='Size' else 64);read.addWidget(f);col.addLayout(read)
            slider=QSlider(Qt.Horizontal);slider.setRange(f.minimum(),maximum);slider.setValue(f.value());slider.setFixedHeight(17)
            slider.valueChanged.connect(f.setValue);f.valueChanged.connect(slider.setValue);col.addWidget(slider);mrow.addLayout(col,1)
        mask.addLayout(mrow);d.mask_size.valueChanged.connect(lambda v:setattr(d.preview,'brush_size',v));d.mask_hardness.valueChanged.connect(lambda v:setattr(d.preview,'hardness',v))
        d.use_mask=ToggleSwitch('Use Inpaint Mask');d.use_mask.toggled.connect(d.preview.set_mask_enabled)
        mr=QHBoxLayout();mr.addWidget(d.use_mask);mr.addStretch();clear=button('Clear',d.preview.clear_mask);clear.setIcon(QIcon(str(Path(__file__).parent/'assets/toolbar-delete.svg')));clear.setIconSize(QSize(13,13));invert=button('◐ Invert',d.preview.invert_mask);mr.addWidget(clear);mr.addWidget(invert);mask.addLayout(mr)
        d.color_label=QLabel('');d.color_label.setObjectName('muted');d.color_label.hide();mask.addWidget(d.color_label);d.preview.colorPicked.connect(d.color_picked)
        d.mask_controls=[d.mask_mode,d.mask_size,d.mask_hardness,d.use_mask,clear,invert];d.preview.maskChanged.connect(d.mask_changed)
        if d.h3_image:
            d.use_mask.setText('Mask output')
            d.use_mask.setToolTip('Generate a complete edit and keep the original outside the painted area.')
            d.pictures = H3Pictures(d, section(sl, 'Reference pictures', 11))
        else:
            ref=section(sl,'Reference Image',11);rrow=QHBoxLayout();d.reference_thumb=QLabel();d.reference_thumb.setFixedSize(80,52);d.reference_thumb.setScaledContents(False);d.reference_thumb.hide();rrow.addWidget(d.reference_thumb)
            d.reference_drop=ReferenceDrop();d.reference_drop.fileDropped.connect(d.load_reference);rrow.addWidget(d.reference_drop,1);ref.addLayout(rrow)
            rr=QHBoxLayout();d.reference_type=DirectorComboBox();d.reference_type.addItems(['Style Reference','Subject Reference','Composition Reference']);rr.addWidget(d.reference_type,1);remove=button('×',d.remove_reference);remove.setToolTip('Remove reference image');rr.addWidget(remove);ref.addLayout(rr)
            d.reference_weight=QDoubleSpinBox();d.reference_weight.setRange(0,1);d.reference_weight.setSingleStep(.05);d.reference_weight.setValue(.7);d.reference_weight.setToolTip('Prompt guidance for reference influence; zero excludes the reference.');ref.addWidget(QLabel('Reference Influence'))
            influence=QHBoxLayout();influence.setSpacing(4);influence.addWidget(QLabel('0'))
            reference_slider=QSlider(Qt.Horizontal);reference_slider.setRange(0,100);reference_slider.setValue(round(d.reference_weight.value()*100));reference_slider.setFixedHeight(17)
            reference_slider.valueChanged.connect(lambda value:d.reference_weight.setValue(value/100))
            d.reference_weight.valueChanged.connect(lambda value:reference_slider.setValue(round(value*100)))
            influence.addWidget(reference_slider,1);influence.addWidget(QLabel('1.0'))
            d.reference_weight.setFixedWidth(66);influence.addWidget(d.reference_weight);ref.addLayout(influence)
            if d.edit_profile.get('image_variant')=='pony':ref.parentWidget().parentWidget().hide()
    prompt=section(sl,'Prompt & Instructions',12);d.editor=MarkdownEdit()
    d.editor.enable_reference_links(lambda: True)
    install_spellcheck(d.editor)
    d.editor.setAcceptRichText(False);d.editor.setFixedHeight(108);d.editor.setPlaceholderText("Describe changes you want to make to this image… (e.g., ‘change suit color to navy blue’, ‘add warm morning sunlight’)")
    d.review=ParagraphDiffReview(d);d.review.decisionMade.connect(lambda *_:d.sync_buttons());d.refine=button('✦  Refine Prompt',d.refine_instruction,role='primary');d.refine.setObjectName('refineImage');prompt.addWidget(d.editor);prompt.addWidget(d.refine)
    if d.mode == 'edit':
        from .boilerplate import insert_button
        model = 'h3_image' if d.h3_image else 'pony' if d.edit_profile.get('image_variant') == 'pony' else 'flux'
        d.insert_template = insert_button(d.owner.settings, lambda: d.editor, [(model, '')], dialog=d)
        prompt.insertWidget(prompt.indexOf(d.refine), d.insert_template)
    if d.mode!='edit':d.editor.parentWidget().parentWidget().hide()
    elif not d.h3_image:
        # Prompt follows the active adapters, so the trigger chips and refinement
        # controls are immediately available after choosing LoRAs.
        prompt_frame=prompt.parentWidget().parentWidget()
        lora_frame=lora_section.parentWidget().parentWidget()
        sl.removeWidget(prompt_frame)
        sl.insertWidget(sl.indexOf(lora_frame)+1,prompt_frame)
    params=section(sl,'Generation Parameters',13)
    if d.mode=='edit':
        profile=d.edit_profile
        if not d.h3_image:
            from .local_lora import active_trigger_words
            triggers=active_trigger_words(profile,'pony' if profile.get('image_variant')=='pony' else 'image')
            d.trigger_box=TriggerChips(', '.join(triggers))
            d.trigger_box.setAccessibleName('Enabled LoRA trigger words')
            trigger_row=QHBoxLayout()
            trigger_row.setSpacing(4);trigger_row.addWidget(QLabel('LoRA triggers'),1)
            copy_triggers=button('Copy',lambda:QApplication.clipboard().setText(d.trigger_box.toPlainText()));copy_triggers.setIcon(QIcon(str(Path(__file__).parent/'assets/toolbar-copy-frame.svg')));copy_triggers.setIconSize(QSize(13,13))
            insert_triggers=button('Insert',lambda:d.editor.insertPlainText(d.trigger_box.toPlainText()))
            copy_triggers.setToolTip('Copy trigger words to the clipboard')
            insert_triggers.setToolTip('Insert trigger words at the prompt cursor')
            trigger_row.addWidget(copy_triggers);trigger_row.addWidget(insert_triggers)
            prompt.addLayout(trigger_row);prompt.addWidget(d.trigger_box);d.update_trigger_box()
            if profile.get('image_variant') == 'pony':
                from .pony_image import PREAMBLE
                d.editor.setPlainText(PREAMBLE)

        def value_slider(minimum,maximum,value,name,display):
            slider=QSlider(Qt.Horizontal);slider.setRange(minimum,maximum);slider.setValue(value);slider.setFixedHeight(18)
            slider.setAccessibleName(name)
            slider.value_label=QLabel(display(slider.value()));slider.value_label.setStyleSheet('font-weight:600;color:#edf0f5')
            slider.valueChanged.connect(lambda current:slider.value_label.setText(display(current)))
            return slider
        steps = profile.get('h3_image_steps', 6) if d.h3_image else profile.get('steps', 30)
        d.steps_slider=value_slider(1 if d.h3_image else 4,100,int(steps),'Image sampling steps',lambda v:f'{v}')
        d.steps_slider.setToolTip('Sampling steps for this image edit. More steps take longer.' +
                                  (' Six uses the original H3-Image schedule.' if d.h3_image else ''))
        params.addWidget(parameter_row('Steps',d.steps_slider,d.steps_slider.value_label))
        model_name=Path(profile.get('image_model') or '').name.lower()
        distilled=d.h3_image or bool(profile.get('image_variant')!='pony' and model_name and 'base' not in model_name)
        d.cfg_slider=value_slider(10,100,round(float(profile.get('pony_cfg',6))*10) if profile.get('image_variant')=='pony' else 10 if distilled else 40,'Image CFG guidance',lambda v:f'{v/10:.1f}')
        d.cfg_slider.setToolTip('CFG controls adherence to the edit prompt; it does not guarantee preservation of the original image.' + (' Distilled Flux models use fixed guidance.' if distilled else ''))
        d.cfg_slider.setEnabled(profile.get('image_variant')=='pony' or not distilled)
        if d.h3_image:
            d.cfg_slider.setRange(10,10)
            params.addWidget(QLabel('CFG 1  ·  H3 distilled  ·  6 steps recommended'))
        else:
            params.addWidget(parameter_row('CFG Scale',d.cfg_slider,d.cfg_slider.value_label))
        if profile.get('image_variant')=='pony':
            d.edit_strength_slider=value_slider(5,100,round(float(profile.get('pony_strength',.65))*100),'Image edit strength',lambda v:f'{v}%')
            d.mask_strength_slider=value_slider(5,100,round(float(profile.get('pony_inpaint_strength',1))*100),'Masked edit strength',lambda v:f'{v}%')
            d.edit_strength_slider.setToolTip('Denoising strength for unmasked image edits.')
            d.mask_strength_slider.setToolTip('Denoising strength inside the painted mask.')
            params.addWidget(parameter_row('Image Edit Strength',d.edit_strength_slider,d.edit_strength_slider.value_label))
            params.addWidget(parameter_row('Mask Edit Strength',d.mask_strength_slider,d.mask_strength_slider.value_label))
        d.resolution=CanvasSelector();d.resolution.aspect.hide()
        if d.h3_image:
            d.resolution.slider.setRange(30,1678)
            d.resolution.canvas_size = h3_canvas
        initial=d.owner.project_output();d.resolution.sync_size(initial['width'],initial['height'])
        canvas=getattr(d.owner,'canvas_selector',None);d.resolution.set_gpu(getattr(canvas,'vram',0),'Selected render GPU', h3_image=d.h3_image)
        d.resolution.size_requested.connect(d.output_changed)
        d.resolution.slider.value_label.hide()
        d.resolution.slider.setMinimumWidth(1);d.resolution.slider.setMaximumWidth(16777215)
        d.resolution.pixel_control.setMinimumWidth(1);d.resolution.pixel_control.setMaximumWidth(16777215)
        d.resolution.pixel_control.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        d.resolution.pixel_control.setFixedHeight(18);d.resolution.slider.setFixedHeight(18)
        d.resolution.slider.setStyleSheet(d.resolution.slider.styleSheet().replace('height:14px; margin:0 6px 12px 6px;', 'height:7px; margin:0 4px;'))
        d.output_readout=QLineEdit();d.output_readout.setAlignment(Qt.AlignRight);d.output_readout.setFixedWidth(145)
        d.output_readout.setToolTip('Enter width × height to change the output size.')
        d.output_readout.setStyleSheet('QLineEdit{background:transparent;border:0;color:#eef0f5;font-weight:600;padding:0} QLineEdit:focus{border:1px solid #9a75f4}')
        d.output_readout.editingFinished.connect(d.apply_output_readout)
        params.addWidget(parameter_row('Output Resolution',d.resolution,d.output_readout))
        if d.h3_image:
            d.match_crop = ActionButton('Match source crop', compact=True, icon=icon(1))
            d.match_crop.clicked.connect(d.match_crop_size)
            params.addWidget(d.match_crop)
        d.update_output_readout()
    d.scale=DirectorComboBox();d.scale.addItem('2×',2);d.scale.addItem('4×',4);d.scale.setCurrentIndex(d.scale.findData(d.upscale_factor))
    if d.mode=='upscale':params.addWidget(labeled('Upscale factor',d.scale))
    else:d.scale.hide()
    sl.addStretch()
    d.status = d.footer_status
    d.status.setText('Loading image…')
    d.footer_button('Cancel', d.reject)
    d.generate = d.footer_button('✦  Generate' if d.mode=='edit' else 'Upscale', d.submit, role='primary')
    d.preview.changed.connect(d.sync_crop);d.preview.historyChanged.connect(d.history_changed);d.preview.zoomChanged.connect(lambda text:d.zoom_label.setText(text));d.editor.textChanged.connect(d.sync_buttons)
    d.preview.historyChanged.emit();d.sync_buttons()


def h3_canvas(ratio, hundredths):
    from math import sqrt
    a, b = ratio
    scale = min(4096/max(a,b), sqrt(hundredths*10000/(a*b)))
    return tuple(max(256, round(n*scale/32)*32) for n in ratio)


class H3Pictures:
    """Keep picture numbers stable while thumbnails arrive out of order."""
    def __init__(self, dialog, layout):
        self.dialog = dialog
        self.rows = []
        self.layout = layout
        hint = QLabel('Picture 1 is the source. Add up to 15 more and refer to them as <Picture 2>, <Picture 3>…')
        hint.setTextFormat(Qt.PlainText)
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.drop = ReferenceDrop(multiple=True)
        self.drop.fileDropped.connect(self.add)
        layout.addWidget(self.drop)

    def add(self, path, role=None, weight=.7):
        from .image_edit_dialog import reference_preview
        if len(self.rows) >= 15:
            self.dialog.status.setText('H3-Image accepts up to 15 additional pictures.')
            return
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0,0,0,0)
        thumb = QLabel('…')
        thumb.setFixedSize(52,48)
        thumb.setToolTip(path)
        line.addWidget(thumb)
        col = QVBoxLayout()
        number = QLabel()
        col.addWidget(number)
        kind = DirectorComboBox()
        kind.addItems(['Style Reference','Subject Reference','Composition Reference'])
        if role:
            kind.setCurrentText(role)
        col.addWidget(kind)
        line.addLayout(col,1)
        influence = QDoubleSpinBox()
        influence.setFixedWidth(66)
        influence.setRange(.01,1)
        influence.setSingleStep(.05)
        influence.setValue(float(weight))
        influence.setToolTip('Influence described in the prompt')
        line.addWidget(influence)
        remove = button('×', lambda: self.remove(row))
        remove.setFixedWidth(26)
        remove.setToolTip('Remove reference picture')
        line.addWidget(remove)
        self.rows.append((row, number, None, kind, influence))
        self.layout.addWidget(row)
        self.renumber()
        self.dialog.sync_buttons()

        def ready(result):
            if self.dialog.disposed:
                return
            for index, entry in enumerate(self.rows):
                if entry[0] is not row:
                    continue
                managed, data = result
                self.rows[index] = (row, number, managed, kind, influence)
                thumb.setToolTip(managed)
                self.dialog.sync_buttons()
                thumb.setPixmap(QPixmap.fromImage(QImage.fromData(data)).scaled(
                    thumb.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

        def failed(message):
            if not self.dialog.disposed and any(entry[0] is row for entry in self.rows):
                thumb.setText('Error')
                thumb.setToolTip(str(message))
                self.dialog.status.setText('Reference import failed. Remove or replace the picture.')
        self.dialog.owner.start_disk_job(reference_preview, (path, self.dialog.project[0]), ready, failed)

    def remove(self, row):
        self.rows = [entry for entry in self.rows if entry[0] is not row]
        row.deleteLater()
        self.renumber()
        self.dialog.sync_buttons()

    def ready(self):
        return all(entry[2] for entry in self.rows)

    def renumber(self):
        self.drop.setEnabled(len(self.rows) < 15)
        for i, (_, number, *_) in enumerate(self.rows, 2):
            number.setText(f'Picture {i}')

    def value(self):
        return [dict(path=path, type=kind.currentText(), weight=influence.value())
                for _, _, path, kind, influence in self.rows]

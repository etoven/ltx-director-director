"""Reference-led, nonmodal Flux image editor presentation."""
from pathlib import Path
from math import gcd
from PySide6.QtCore import Qt,QSize,QRectF,Signal
from PySide6.QtGui import QIcon,QPixmap,QImage,QPainter,QColor
from PySide6.QtWidgets import (QWidget,QFrame,QVBoxLayout,QHBoxLayout,QGridLayout,QLabel,
    QPushButton,QToolButton,QSpinBox,QDoubleSpinBox,QSlider,QCheckBox,QComboBox,QTextEdit,
    QScrollArea,QButtonGroup,QFileDialog,QApplication,QSizePolicy)
from .diff_review import ParagraphDiffReview


def icon(index):
    sheet=QPixmap(str(Path(__file__).parent/'assets/image-editor-tools.png'))
    tile=sheet.copy(index%8*96,index//8*96,96,96);result=QIcon(tile)
    active=tile.copy();painter=QPainter(active);painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn);painter.fillRect(active.rect(),QColor('#4b9eff'));painter.end()
    result.addPixmap(active,QIcon.Mode.Normal,QIcon.State.On);return result


class ReferenceDrop(QPushButton):
    fileDropped=Signal(str)
    def __init__(self):
        super().__init__('Click or drag reference image');self.setAcceptDrops(True)
        self.setObjectName('referenceDrop');self.setMinimumHeight(104);self.setIcon(icon(11));self.setIconSize(QSize(28,28))
        self.clicked.connect(self.pick)
    def pick(self):
        path,_=QFileDialog.getOpenFileName(self,'Reference image','','Images (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff)')
        if path:self.fileDropped.emit(path)
    def dragEnterEvent(self,event):
        if event.mimeData().hasUrls() and any(u.isLocalFile() for u in event.mimeData().urls()):event.acceptProposedAction()
    def dropEvent(self,event):
        for url in event.mimeData().urls():
            if url.isLocalFile():self.fileDropped.emit(url.toLocalFile());event.acceptProposedAction();break


def button(text,slot=None,index=None):
    b=QPushButton(text)
    if index is not None:b.setIcon(icon(index));b.setIconSize(QSize(22,22))
    if slot:b.clicked.connect(slot)
    return b


def section(parent,title,index):
    frame=QFrame();frame.setObjectName('editorSection');outer=QVBoxLayout(frame);outer.setContentsMargins(16,14,16,16);outer.setSpacing(10)
    heading=QToolButton();heading.setText(title);heading.setIcon(icon(index));heading.setIconSize(QSize(23,23));heading.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    heading.setObjectName('sectionHeading');heading.setCheckable(True);heading.setChecked(True);heading.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    body=QWidget();body_layout=QVBoxLayout(body);body_layout.setContentsMargins(0,0,0,0);body_layout.setSpacing(10)
    outer.addWidget(heading);outer.addWidget(body);heading.toggled.connect(body.setVisible);parent.addWidget(frame)
    return body_layout


def labeled(label,widget):
    w=QWidget();l=QVBoxLayout(w);l.setContentsMargins(0,0,0,0);l.setSpacing(5);t=QLabel(label);t.setObjectName('muted');l.addWidget(t);l.addWidget(widget);return w


def build(d):
    from .image_mask import EditorPreview
    from .canvas_selector import CanvasSelector
    from .canvas_selector import ValueBarSlider
    from .local_generation import load_profile
    d.setObjectName('fluxImageEditor');d.setWindowModality(Qt.WindowModality.NonModal);d.setModal(False)
    d.setWindowTitle(('Edit Image with Flux' if d.mode=='edit' else 'Upscale Image with AI')+' — Prompt Director')
    screen=d.screen().availableGeometry();d.resize(min(1480,round(screen.width()*.92)),min(1010,round(screen.height()*.90)))
    d.setMinimumSize(850,580)
    d.setStyleSheet('''
    QDialog#fluxImageEditor{background:#12171d;color:#dce2e9;}
    QDialog#fluxImageEditor QWidget{color:#dce2e9;font-size:13px;}
    QDialog#fluxImageEditor QLabel{background:transparent;border:0;}
    QDialog#fluxImageEditor QLabel#muted{color:#96a2af;}
    QFrame#editorTop,QFrame#editorFooter{background:#20252c;border:1px solid #39414b;}
    QFrame#toolRail{background:#20262d;border:1px solid #444d58;border-radius:12px;}
    QFrame#editorSection{background:#20262d;border:0;border-bottom:1px solid #3b434e;}
    QToolButton#sectionHeading{background:transparent;border:0;text-align:left;font-size:16px;font-weight:600;padding:0;}
    QDialog#fluxImageEditor QPushButton,QDialog#fluxImageEditor QToolButton{background:#2b333e;border:1px solid #4a5665;border-radius:7px;padding:7px 10px;}
    QDialog#fluxImageEditor QPushButton:hover,QDialog#fluxImageEditor QToolButton:hover{background:#354354;border-color:#6b879e;}
    QDialog#fluxImageEditor QPushButton:disabled{color:#697482;border-color:#333c48;}
    QDialog#fluxImageEditor QToolButton#editorTool{background:transparent;border:1px solid transparent;padding:8px 2px;font-size:12px;}
    QDialog#fluxImageEditor QToolButton#editorTool:checked{background:#283b5d;border:1px solid #4985ec;color:#e8f1ff;}
    QDialog#fluxImageEditor QLineEdit,QDialog#fluxImageEditor QAbstractSpinBox,QDialog#fluxImageEditor QComboBox,QDialog#fluxImageEditor QTextEdit{background:#171d24;border:1px solid #45505e;border-radius:7px;padding:6px;selection-background-color:#345ead;}
    QDialog#fluxImageEditor QTextEdit{font-size:14px;}
    QDialog#fluxImageEditor QSlider::groove:horizontal{height:5px;background:#394350;border-radius:2px;}
    QDialog#fluxImageEditor QSlider::sub-page:horizontal{background:#497aef;border-radius:2px;}
    QDialog#fluxImageEditor QSlider::handle:horizontal{width:15px;margin:-5px 0;background:#aab8cb;border-radius:7px;}
    QDialog#fluxImageEditor QPushButton#refineImage{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #263852,stop:1 #3d2c51);border:1px solid #a56df0;}
    QDialog#fluxImageEditor QPushButton#generateImage{background:#4869ef;border:1px solid #6e87ff;font-weight:600;font-size:16px;padding:9px 18px;}
    QDialog#fluxImageEditor QPushButton#referenceDrop{border:1px dashed #617080;background:#252d38;color:#aebaca;}
    QDialog#fluxImageEditor QScrollArea{border:0;background:#20262d;}
    QDialog#fluxImageEditor QScrollBar:vertical{background:#20262d;width:8px;}
    QDialog#fluxImageEditor QScrollBar::handle:vertical{background:#4c5867;border-radius:4px;min-height:24px;}
    ''')
    root=QVBoxLayout(d);root.setContentsMargins(0,0,0,0);root.setSpacing(0)
    top=QFrame();top.setObjectName('editorTop');tl=QHBoxLayout(top);tl.setContentsMargins(20,12,20,12)
    info=QVBoxLayout();d.file_label=QLabel(Path(d.input_segment.media_path).name or d.segment.name);d.file_label.setTextFormat(Qt.TextFormat.PlainText);d.file_label.setToolTip(d.file_label.text());d.file_label.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);d.file_label.setStyleSheet('font-size:19px;font-weight:600;')
    d.source_label=QLabel('Loading image…');d.source_label.setObjectName('muted');info.addWidget(d.file_label);info.addWidget(d.source_label);tl.addLayout(info,1)
    d.preview=EditorPreview();d.preview.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
    for text,slot,idx in (('100%',lambda:d.preview.set_zoom(1),None),('Fit',d.preview.fit,15),('−',lambda:d.preview.zoom_by(1/1.2),None),('+',lambda:d.preview.zoom_by(1.2),None)):
        tl.addWidget(button(text,slot,idx))
    d.undo=button('Undo',d.preview.undo,9);d.redo=button('Redo',d.preview.redo,10);tl.addWidget(d.undo);tl.addWidget(d.redo);tl.addWidget(button('Reset',d.reset_all,8));root.addWidget(top)
    main=QHBoxLayout();main.setContentsMargins(14,14,0,12);main.setSpacing(14);root.addLayout(main,1)
    rail=QFrame();rail.setObjectName('toolRail');rail.setFixedWidth(82);rl=QVBoxLayout(rail);rl.setContentsMargins(6,8,6,8);rl.setSpacing(5)
    d.tool_buttons={};d.tool_group=QButtonGroup(d)
    tools=(('Select /\nMove','move',0),('Crop','crop',1),('Inpaint\nBrush','brush',2),('Eraser','eraser',3),('Mask\nSelection','selection',4),('Color\nPicker','picker',5),('Zoom','zoom',6))
    for text,key,idx in tools:
        if d.mode!='edit' and key in ('brush','eraser','selection','picker'):continue
        b=QToolButton();b.setText(text);b.setIcon(icon(idx));b.setIconSize(QSize(30,30));b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon);b.setCheckable(True);b.setObjectName('editorTool');b.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        b.clicked.connect(lambda checked=False,k=key:d.set_tool(k));d.tool_group.addButton(b);rl.addWidget(b);d.tool_buttons[key]=b
    rl.addStretch();settings=QToolButton();settings.setIcon(icon(7));settings.setIconSize(QSize(28,28));settings.setText('Settings');settings.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon);settings.setObjectName('editorTool');settings.clicked.connect(d.owner.open_settings);rl.addWidget(settings);main.addWidget(rail)
    center=QVBoxLayout();center.setContentsMargins(0,0,0,0);center.addWidget(d.preview,1)
    zoomrow=QHBoxLayout();zoomrow.addStretch();zoomrow.addWidget(button('−',lambda:d.preview.zoom_by(1/1.2)));d.zoom_label=QLabel('Fit');zoomrow.addWidget(d.zoom_label);zoomrow.addWidget(button('+',lambda:d.preview.zoom_by(1.2)));zoomrow.addWidget(button('Fit to Screen',d.preview.fit,15));zoomrow.addStretch();center.addLayout(zoomrow);main.addLayout(center,1)
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFixedWidth(382);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff);d.sidebar=scroll
    side=QWidget();sl=QVBoxLayout(side);sl.setContentsMargins(0,0,0,0);sl.setSpacing(0);scroll.setWidget(side);main.addWidget(scroll)
    crop=section(sl,'Crop Settings',1);d.crop_preset=QComboBox()
    for text,ratio in (('Original',None),('Free',False),('16:9',(16,9)),('1:1',(1,1)),('4:3',(4,3)),('3:2',(3,2)),('9:16',(9,16)),('2:3',(2,3))):d.crop_preset.addItem(text,ratio)
    crop.addWidget(labeled('Preset aspect ratio',d.crop_preset));d.crop_preset.currentIndexChanged.connect(d.preset_changed)
    grid=QGridLayout();d.fields={}
    for key,row,col,title in (('Width',0,0,'Width'),('Height',0,1,'Height'),('Left',1,0,'Position X'),('Top',1,1,'Position Y')):
        f=QSpinBox();f.setRange(0,100000);f.setSuffix(' px');f.valueChanged.connect(lambda value,k=key:d.numeric_crop(k));d.fields[key]=f;grid.addWidget(labeled(title,f),row,col)
    crop.addLayout(grid);d.keep_aspect=QCheckBox('Maintain aspect ratio');d.keep_aspect.setChecked(True);d.keep_aspect.toggled.connect(d.lock_changed);crop.addWidget(d.keep_aspect);crop.addWidget(button('Reset Crop',d.reset_crop))
    d.mask_controls=[];d.reference_path=''
    if d.mode=='edit':
        mask=section(sl,'Brush & Mask',2);d.mask_mode=QComboBox()
        for text,key in (('Crop','crop'),('Brush','brush'),('Eraser','eraser'),('Select / Move','move'),('Mask Selection','selection'),('Color Picker','picker'),('Zoom','zoom')):d.mask_mode.addItem(text,key)
        d.mask_mode.hide();d.mask_mode.currentIndexChanged.connect(d.mask_tool_changed)
        d.mask_size=QSpinBox();d.mask_size.setRange(1,4096);d.mask_size.setValue(64);d.mask_size.setSuffix(' px')
        d.mask_hardness=QSpinBox();d.mask_hardness.setRange(0,100);d.mask_hardness.setValue(75);d.mask_hardness.setSuffix('%');d.mask_hardness.setToolTip('GIMP-style brush hardness; a solid center and soft falloff.')
        mrow=QHBoxLayout()
        for label,f,maximum in (('Size',d.mask_size,4096),('Hardness',d.mask_hardness,100)):
            col=QVBoxLayout();col.addWidget(QLabel(label));slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(f.minimum(),maximum);slider.setValue(f.value());slider.valueChanged.connect(f.setValue);f.valueChanged.connect(slider.setValue);col.addWidget(slider);col.addWidget(f);mrow.addLayout(col)
        mask.addLayout(mrow);d.mask_size.valueChanged.connect(lambda v:setattr(d.preview,'brush_size',v));d.mask_hardness.valueChanged.connect(lambda v:setattr(d.preview,'hardness',v))
        d.use_mask=QCheckBox('Use Inpaint Mask');d.use_mask.toggled.connect(d.preview.set_mask_enabled)
        mr=QHBoxLayout();mr.addWidget(d.use_mask);mr.addStretch();clear=button('Clear',d.preview.clear_mask);invert=button('Invert',d.preview.invert_mask);mr.addWidget(clear);mr.addWidget(invert);mask.addLayout(mr)
        d.color_label=QLabel('');d.color_label.setObjectName('muted');mask.addWidget(d.color_label);d.preview.colorPicked.connect(d.color_picked)
        d.mask_controls=[d.mask_mode,d.mask_size,d.mask_hardness,d.use_mask,clear,invert];d.preview.maskChanged.connect(d.mask_changed)
        ref=section(sl,'Reference Image',11);rrow=QHBoxLayout();d.reference_thumb=QLabel();d.reference_thumb.setFixedSize(104,88);d.reference_thumb.setScaledContents(False);d.reference_thumb.hide();rrow.addWidget(d.reference_thumb)
        d.reference_drop=ReferenceDrop();d.reference_drop.fileDropped.connect(d.load_reference);rrow.addWidget(d.reference_drop,1);ref.addLayout(rrow)
        rr=QHBoxLayout();d.reference_type=QComboBox();d.reference_type.addItems(['Style Reference','Subject Reference','Composition Reference']);rr.addWidget(d.reference_type,1);remove=button('×',d.remove_reference);remove.setToolTip('Remove reference image');rr.addWidget(remove);ref.addLayout(rr)
        d.reference_weight=QDoubleSpinBox();d.reference_weight.setRange(0,1);d.reference_weight.setSingleStep(.05);d.reference_weight.setValue(.7);d.reference_weight.setToolTip('Prompt guidance for reference influence; zero excludes the reference.');ref.addWidget(labeled('Reference influence',d.reference_weight))
    prompt=section(sl,'Prompt & Instructions',12);d.editor=QTextEdit();d.editor.setAcceptRichText(False);d.editor.setMinimumHeight(100);d.editor.setMaximumHeight(190);d.editor.setPlaceholderText("Describe changes you want to make to this image… (e.g., ‘change suit color to navy blue’, ‘add warm morning sunlight’)")
    d.review=ParagraphDiffReview(d);d.review.decisionMade.connect(lambda *_:d.sync_buttons());d.refine=button('✦  Refine Prompt',d.refine_instruction);d.refine.setObjectName('refineImage');prompt.addWidget(d.editor);prompt.addWidget(d.refine)
    if d.mode!='edit':d.editor.parentWidget().parentWidget().hide()
    params=section(sl,'Generation Parameters',13)
    if d.mode=='edit':
        profile=load_profile(d.owner.settings)
        def value_slider(minimum, maximum, value, name, display):
            slider=ValueBarSlider(Qt.Orientation.Horizontal)
            slider.setRange(minimum,maximum);slider.setValue(value);slider.setFixedHeight(22)
            slider.setAccessibleName(name)
            slider.setStyleSheet("""QSlider {background:transparent;border:0;padding:0;}
                QSlider::groove:horizontal {height:14px;border-radius:3px;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #438bad,stop:0.5 #48c0af,stop:1 #bf84d9);}
                QSlider::sub-page:horizontal, QSlider::add-page:horizontal {background:transparent;border:0;}
                QSlider::handle:horizontal {width:12px;margin:-4px 0;border-radius:6px;background:#e0eef4;border:1px solid #507889;}""")
            slider.valueChanged.connect(lambda current:slider.value_label.setText(display(current)))
            slider.value_label.setText(display(slider.value()))
            return slider
        d.steps_slider=value_slider(4,100,int(profile.get('steps',30)),'Image sampling steps',lambda v:f'{v} steps')
        d.steps_slider.setToolTip('Sampling steps for this image edit. More steps take longer.')
        params.addWidget(labeled('Steps',d.steps_slider))
        model_name=Path(profile.get('image_model') or '').name.lower()
        distilled=bool(model_name and 'base' not in model_name)
        d.cfg_slider=value_slider(10,100,10 if distilled else 40,'Image CFG guidance',lambda v:f'CFG {v/10:.1f}')
        d.cfg_slider.setToolTip('CFG controls adherence to the edit prompt; it does not guarantee preservation of the original image.' + (' Distilled Flux models use fixed guidance.' if distilled else ''))
        d.cfg_slider.setEnabled(not distilled)
        cfg_widget=QWidget();cfg_layout=QVBoxLayout(cfg_widget);cfg_layout.setContentsMargins(0,0,0,0);cfg_layout.setSpacing(1)
        cfg_layout.addWidget(d.cfg_slider)
        labels=QHBoxLayout();labels.addWidget(QLabel('Creative'));labels.addStretch();labels.addWidget(QLabel('Original'));cfg_layout.addLayout(labels)
        params.addWidget(labeled('CFG',cfg_widget))
        d.resolution=CanvasSelector();d.resolution.aspect.hide();initial=d.owner.project_output();d.resolution.sync_size(initial['width'],initial['height']);canvas=getattr(d.owner,'canvas_selector',None);d.resolution.set_gpu(getattr(canvas,'vram',0),'Selected render GPU');d.resolution.size_requested.connect(d.output_changed);params.addWidget(labeled('Output Size',d.resolution))
    d.scale=QComboBox();d.scale.addItem('2×',2);d.scale.addItem('4×',4);d.scale.setCurrentIndex(d.scale.findData(d.upscale_factor))
    if d.mode=='upscale':params.addWidget(labeled('Upscale factor',d.scale))
    else:d.scale.hide()
    sl.addStretch();footer=QFrame();footer.setObjectName('editorFooter');fl=QHBoxLayout(footer);fl.setContentsMargins(20,12,20,12);d.status=QLabel('Loading image…');d.status.setWordWrap(True);d.status.setObjectName('muted');fl.addWidget(d.status,1);fl.addWidget(button('Cancel',d.reject))
    d.generate=button('✦  Generate' if d.mode=='edit' else 'Upscale',d.submit);d.generate.setObjectName('generateImage');fl.addWidget(d.generate);root.addWidget(footer)
    d.preview.changed.connect(d.sync_crop);d.preview.historyChanged.connect(d.history_changed);d.preview.zoomChanged.connect(lambda text:d.zoom_label.setText(text));d.editor.textChanged.connect(d.sync_buttons)
    d.tool_buttons['crop'].setChecked(True);d.preview.historyChanged.emit();d.sync_buttons()

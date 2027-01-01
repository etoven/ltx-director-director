"""Local model setup and generation previews, with no ML imports on Qt's thread."""
from __future__ import annotations
from .director_controls import ActionButton, DirectorComboBox
from .file_dialogs import choose_document_open, choose_directory
import copy
import json
from pathlib import Path
import sys
import threading
from PySide6.QtCore import Qt, Signal, QEvent, QSignalBlocker
from PySide6.QtGui import QPixmap, QValidator
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel,
    QLineEdit, QComboBox, QPushButton, QCheckBox, QSpinBox, QTabWidget,
    QMessageBox, QDoubleSpinBox, QPlainTextEdit, QAbstractSpinBox, QScrollArea, QSizePolicy)
from .local_generation import (load_profile, scan_models, recommended_variant, recommended_writer, run_request)


class SeedSpinBox(QAbstractSpinBox):
    """Qt's ordinary integer spin box truncates the 64-bit seeds H3 accepts."""
    MAXIMUM = 2**64 - 1

    def __init__(self):
        super().__init__(); self.lineEdit().setMaxLength(20); self.setValue(42)

    def value(self):
        return min(self.MAXIMUM, max(0, int(self.lineEdit().text() or '0')))

    def setValue(self, value):
        self.lineEdit().setText(str(min(self.MAXIMUM, max(0, int(value)))))

    def validate(self, text, pos):
        state = QValidator.State
        if not text: return state.Intermediate, text, pos
        return (state.Acceptable if text.isascii() and text.isdecimal() and int(text) <= self.MAXIMUM else state.Invalid), text, pos

    def fixup(self, text):
        return str(min(self.MAXIMUM, max(0, int(text or '0')))) if text.isascii() and text.isdecimal() else '0'

    def stepBy(self, steps):
        self.setValue(self.value() + steps)

    def stepEnabled(self):
        flags = QAbstractSpinBox.StepEnabledFlag.StepNone
        if self.value() > 0: flags |= QAbstractSpinBox.StepEnabledFlag.StepDownEnabled
        if self.value() < self.MAXIMUM: flags |= QAbstractSpinBox.StepEnabledFlag.StepUpEnabled
        return flags


def progress_text(event):
    percent = event.get('percent'); eta = event.get('eta_seconds')
    label = f'{round(percent)}%' if isinstance(percent, (float, int)) else event.get('message', 'Preparing…')
    if isinstance(eta, (float, int)) and eta > 0:
        seconds = round(eta); label += f' · ~{seconds // 60}m {seconds % 60:02d}s left'
    return label


class ProgressPill(QLabel):
    def __init__(self, parent, bottom_margin=10, anchor=None, *, top_left=False):
        super().__init__(parent)
        self.bottom_margin = bottom_margin; self.anchor = anchor
        self.top_left = top_left
        parent.installEventFilter(self)
        if isinstance(anchor, QWidget):
            anchor.installEventFilter(self)
        self.setStyleSheet('background:rgba(12,28,40,230);color:#d5f9f0;border:1px solid #497f8a;'
                           'border-radius:10px;padding:4px 9px;font-size:11px')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def reposition(self):
        target = self.anchor() if callable(self.anchor) else self.anchor
        if self.top_left:
            corner = target.mapTo(self.parent(), target.rect().topLeft()) if target else self.parent().rect().topLeft()
            self.move(corner.x() + 10, corner.y() + 10)
            return
        corner = target.mapTo(self.parent(), target.rect().bottomRight()) if target else self.parent().rect().bottomRight()
        self.move(max(4, corner.x() - self.width() - 9),
                  max(4, corner.y() - self.height() - self.bottom_margin + 1))

    def update_event(self, event):
        self.setText(progress_text(event)); self.adjustSize(); self.reposition()
        self.show(); self.raise_()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show): self.reposition()
        return super().eventFilter(watched, event)


class GenerationLog(QWidget):
    """Bounded, plain-text live diagnostics, retained until the next job."""
    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self); layout.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.toggle = QCheckBox('Verbose output'); self.toggle.setChecked(True)
        row.addWidget(self.toggle); row.addStretch()
        self.copy_button = ActionButton('Copy output')
        self.copy_button.clicked.connect(self.copy_output); row.addWidget(self.copy_button)
        layout.addLayout(row)
        self.output = QPlainTextEdit(); self.output.setReadOnly(True)
        self.output.document().setMaximumBlockCount(1500)
        self.output.setMaximumHeight(145); self.output.setMinimumHeight(70)
        self.output.setPlaceholderText('Model loading, sampling progress and errors appear here.')
        self.output.setStyleSheet('font-family:monospace;font-size:11px')
        self.toggle.toggled.connect(self.output.setVisible); layout.addWidget(self.output)

    def copy_output(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.output.toPlainText())

    def clear(self): self.output.clear()

    def receive_event(self, event):
        if event.get('kind') in ('log', 'progress', 'error'):
            message = event.get('message', '')
            if message: self.output.appendPlainText(str(message))
        elif event.get('kind') == 'result' and event.get('path'):
            seed = f' · seed {event["seed"]}' if event.get('seed') is not None else ''
            self.output.appendPlainText('Saved ' + str(event['path']) + seed)


from .lora_tiles import LoraList


class LocalModelsPanel(QWidget):
    stateChanged = Signal()
    def __init__(self, owner, profile=None, *, include_loras=True):
        super().__init__()
        self.owner = owner
        self.profile = copy.deepcopy(profile or load_profile(owner.settings))
        self.serial = 0; self.cancel = threading.Event(); self.busy = False; self.disposed = False; self.verified_engine = None
        layout = QVBoxLayout(self)
        note = QLabel('Choose your own files or download a matching set. Generation runs inside Director’s private Python worker. '
                      'Model weights, configurations and the inference engine are separate setup steps.')
        note.setWordWrap(True); layout.addWidget(note); self.note = note
        self.tabs = QTabWidget(); layout.addWidget(self.tabs)
        from .local_generation import data_root, default_profile
        self.model_dir = data_root() / 'models'
        self.base_paths = default_profile()
        self.fields = {}
        sections = [
            ('Engine', [('python', 'Inference Python'), ('models_root', 'Model folder')]),
            ('Video · H3', [('video_model', 'Pruned H3 checkpoint'), ('video_encoder', 'H3 text encoder · INT8 / NVFP4'),
                ('video_vae', 'Video VAE'), ('tiny_vae_path', 'TinyVAE preview'), ('audio_vae', 'Audio VAE'), ('video_assets', 'Processor / tokenizer folder')]),
            ('Images · Flux', [('image_model', 'Flux Klein checkpoint'), ('image_encoder', 'Qwen text encoder'),
                ('image_vae', 'Flux 2 VAE'), ('image_assets', 'Flux configuration folder')]),
            ('Images · Pony', [('pony_model', 'Pony Realism checkpoint'), ('pony_assets', 'Pony configuration folder')]),
            ('Writing · local', [('llm_model', 'Complete instruction-model folder')]),
            ('Image upscaler', [('upscale_model', 'Real-ESRGAN general-x4v3 checkpoint')]),
            ('Images · H3', [('h3_image_model', 'H3-Image checkpoint'), ('h3_image_vae', 'H3-Image VAE'),
                             ('h3_image_encoder', 'Encoder override'), ('h3_image_assets', 'Processor override')]),
        ]
        for title, fields in sections:
            page = QWidget(); form = QFormLayout(page); self.tabs.addTab(page, title)
            for key, label in fields:
                row = QHBoxLayout(); field = QLineEdit(str(self.profile.get(key, '')))
                self.fields[key] = field; row.addWidget(field)
                browse = ActionButton('…', compact=True); browse.setFixedWidth(30)
                browse.clicked.connect(lambda _, k=key: self.browse(k)); row.addWidget(browse)
                form.addRow(label, row)
        self.h3_reserve = QDoubleSpinBox()
        self.h3_reserve.setRange(1, 10)
        self.h3_reserve.setSingleStep(.5)
        self.h3_reserve.setSuffix(' GiB')
        self.h3_reserve.setValue(float(self.profile.get('h3_image_reserve', 2.5)))
        form.addRow('VRAM reserve', self.h3_reserve)
        self.h3_image_steps = QSpinBox()
        self.h3_image_steps.setRange(1, 100)
        self.h3_image_steps.setValue(int(self.profile.get('h3_image_steps', 6)))
        self.h3_image_steps.setToolTip('Default for H3-Image generation and new edits. Six steps use the original distilled schedule.')
        form.addRow('Default sampling steps', self.h3_image_steps)
        self.h3_image_preview_tiny = QCheckBox('Use TinyVAE for step previews')
        self.h3_image_preview_tiny.setChecked(self.profile.get('h3_image_preview_tiny') is True)
        self.h3_image_preview_tiny.setToolTip('Uses the TinyVAE file from Video · H3. Final images always use the full H3-Image VAE.')
        form.addRow('Preview', self.h3_image_preview_tiny)
        self.h3_tiny_download = ActionButton('Download shared TinyVAE · 22 MB')
        self.h3_tiny_download.clicked.connect(lambda: self.setup('download', task='tiny'))
        form.addRow('', self.h3_tiny_download)
        note = QLabel('Generation and editing · CFG 1. Six steps are recommended. Other counts resample the distilled schedule. '
                      'Download adds the INT8 checkpoint and FP16 image VAE. Leave both overrides blank '
                      'to reuse the encoder and processor from Video · H3.')
        note.setWordWrap(True)
        form.addRow(note)
        h3_buttons = QHBoxLayout()
        self.h3_prepare = ActionButton('Get processor files')
        self.h3_download = ActionButton('Download H3-Image…')
        self.h3_prepare.clicked.connect(lambda: self.setup('assets', task='h3_image'))
        self.h3_download.clicked.connect(self.h3_download_clicked)
        h3_buttons.addWidget(self.h3_prepare)
        h3_buttons.addWidget(self.h3_download)
        form.addRow(h3_buttons)
        upscaler_form = self.tabs.widget(5).layout()
        upscaler_note = QLabel('Real-ESRGAN general-x4v3 · SRVGG compact / 32 layers · FP32. Native 4×; 2× uses a high-quality reduction. Uses the Engine device and the render queue.')
        upscaler_note.setWordWrap(True);upscaler_form.addRow(upscaler_note)
        self.upscale_tile = QSpinBox();self.upscale_tile.setRange(64,512);self.upscale_tile.setSingleStep(64)
        self.upscale_tile.setValue(int(self.profile.get('upscale_tile',256)))
        upscaler_form.addRow('Tile size · input pixels',self.upscale_tile)
        upscaler_buttons = QHBoxLayout()
        upscale_download = ActionButton('Download model');upscale_check = ActionButton('Check upscaler')
        upscale_download.clicked.connect(lambda:self.upscale_setup('download'))
        upscale_check.clicked.connect(lambda:self.upscale_setup('upscale_probe'))
        upscaler_buttons.addWidget(upscale_download);upscaler_buttons.addWidget(upscale_check)
        upscaler_form.addRow(upscaler_buttons)
        engine_form = self.tabs.widget(0).layout()
        self.device = DirectorComboBox(); self.device.addItem('NVIDIA GPU', 'cuda'); self.device.addItem('CPU · images / writing · slower', 'cpu')
        self.device.setCurrentIndex(max(0, self.device.findData(self.profile.get('device', 'cuda'))))
        engine_form.addRow('Compute on', self.device)
        self.offload = QCheckBox('Move model layers out of GPU memory when idle')
        self.offload.setChecked(self.profile.get('offload', True)); engine_form.addRow('', self.offload)
        self.steps = QSpinBox(); self.steps.setRange(4, 100); self.steps.setValue(int(self.profile.get('steps', 30)))
        engine_form.addRow('Default image sampling steps', self.steps)
        self.every = QSpinBox(); self.every.setRange(1, 50); self.every.setValue(int(self.profile.get('preview_every', 5)))
        self.variant = DirectorComboBox(); self.variant.addItem('Klein Base 4B · FP8 · lower memory', '4b')
        self.variant.addItem('Klein Base 9B · FP8 · more detail, more memory', '9b')
        flux_variant = self.profile.get('flux_variant') or (self.profile.get('image_variant') if self.profile.get('image_variant') in ('4b','9b') else '9b' if '9b' in self.profile.get('image_model','').lower() else '4b')
        self.variant.setCurrentIndex(max(0, self.variant.findData(flux_variant)))
        self.image_family=DirectorComboBox()
        self.image_family.addItem('Local · Flux 2 Klein','flux')
        self.image_family.addItem('Local · Pony Realism v2.2','pony')
        self.image_family.addItem('Local · MiniMax H3-Image','h3_image')
        self.image_family.setCurrentIndex(max(0,self.image_family.findData(self.profile.get('image_variant'))))
        self.tabs.widget(2).layout().insertRow(0, 'Image model', self.variant)
        from .pony_image import NEGATIVE
        form = self.tabs.widget(3).layout()
        self.pony_cfg = QDoubleSpinBox(); self.pony_cfg.setRange(1, 15); self.pony_cfg.setSingleStep(.5); self.pony_cfg.setValue(float(self.profile.get('pony_cfg',6)))
        self.pony_strength = QDoubleSpinBox(); self.pony_strength.setRange(.05,1); self.pony_strength.setSingleStep(.05); self.pony_strength.setValue(float(self.profile.get('pony_strength',.65)))
        self.pony_inpaint_strength = QDoubleSpinBox()
        self.pony_inpaint_strength.setRange(.05,1); self.pony_inpaint_strength.setSingleStep(.05)
        self.pony_inpaint_strength.setValue(float(self.profile.get('pony_inpaint_strength',1)))
        self.pony_inpaint_strength.setToolTip('Full strength regenerates the painted area; lower values retain more source details.')
        self.pony_preview_vae=QCheckBox('Decode Pony previews with VAE (slower)')
        self.pony_preview_vae.setChecked(bool(self.profile.get('pony_preview_vae',self.profile.get('image_preview_vae',False))))
        self.pony_preview_every=QSpinBox();self.pony_preview_every.setRange(1,50)
        self.pony_preview_every.setValue(int(self.profile.get('pony_preview_every',self.profile.get('preview_every',5))))
        self.pony_negative = QLineEdit(self.profile.get('pony_negative',NEGATIVE))
        form.addRow('Pony CFG', self.pony_cfg)
        form.addRow('Pony image edit strength', self.pony_strength)
        form.addRow('Pony masked edit strength', self.pony_inpaint_strength)
        form.addRow('Pony negative prompt', self.pony_negative)
        form.addRow('',self.pony_preview_vae)
        form.addRow('Pony preview every N steps',self.pony_preview_every)
        self.image_preview_vae=QCheckBox('Decode image previews with VAE (slower)')
        self.image_preview_vae.setChecked(self.profile.get('image_preview_vae',False) is True)
        self.image_preview_vae.setToolTip('Off: project the existing clean latent estimate to approximate RGB without VAE decoding. On: periodically decode the estimate through the VAE. The final saved image is always decoded.')
        self.tabs.widget(2).layout().insertRow(1, '', self.image_preview_vae)
        self.tabs.widget(2).layout().insertRow(2, 'Image preview every N steps', self.every)
        self.writer_repo = DirectorComboBox(); self.writer_repo.setEditable(True)
        self.writer_repo.addItems(['Qwen/Qwen3-1.7B', 'Qwen/Qwen3-4B-Instruct-2507', 'Qwen/Qwen3-8B', 'Qwen/Qwen3-14B'])
        self.writer_repo.setCurrentText(self.profile.get('writer_repo', 'Qwen/Qwen3-4B-Instruct-2507'))
        self.tabs.widget(4).layout().insertRow(0, 'Download writing model', self.writer_repo)
        self.video_variant = DirectorComboBox(); self.video_variant.addItem('Ref2VA · reference media', 'ref2va')
        self.video_variant.addItem('FL2VA · text / first and last frame', 'fl2va')
        self.video_variant.setCurrentIndex(max(0, self.video_variant.findData(self.profile.get('video_variant', 'ref2va'))))
        self.tabs.widget(1).layout().insertRow(0, 'H3 workflow', self.video_variant)
        self.video_random_seed = QCheckBox('Random for each render')
        self.video_seed = SeedSpinBox()
        seed = int(self.profile.get('video_seed', -1))
        self.video_seed.setValue(max(0, seed) if seed >= 0 else 42)
        self.video_random_seed.setChecked(seed < 0); self.video_seed.setEnabled(seed >= 0)
        self.video_random_seed.toggled.connect(lambda random: self.video_seed.setEnabled(not random))
        seed_row = QHBoxLayout(); seed_row.addWidget(self.video_random_seed); seed_row.addWidget(self.video_seed)
        self.tabs.widget(1).layout().insertRow(1, 'Seed', seed_row)
        self.video_steps = QSpinBox(); self.video_steps.setRange(4, 100); self.video_steps.setValue(int(self.profile.get('video_steps', 20)))
        self.tabs.widget(1).layout().insertRow(2, 'Video sampling steps', self.video_steps)
        self.video_sampler = DirectorComboBox(); self.video_sampler.addItem('RES multistep · simple schedule', 'res_multistep'); self.video_sampler.addItem('Euler · native flow schedule', 'euler')
        self.video_sampler.setCurrentIndex(max(0, self.video_sampler.findData(self.profile.get('video_sampler', 'res_multistep'))))
        self.tabs.widget(1).layout().insertRow(3, 'Video sampler', self.video_sampler)
        self.video_width = QSpinBox(); self.video_width.setRange(256, 2048); self.video_width.setSingleStep(32); self.video_width.setValue(int(self.profile.get('video_width', 960)))
        self.video_height = QSpinBox(); self.video_height.setRange(256, 2048); self.video_height.setSingleStep(32); self.video_height.setValue(int(self.profile.get('video_height', 544)))
        canvas = QHBoxLayout(); canvas.addWidget(self.video_width); canvas.addWidget(QLabel('×')); canvas.addWidget(self.video_height)
        self.tabs.widget(1).layout().insertRow(4, 'Maximum resolution', canvas)
        self.video_duration = QDoubleSpinBox(); self.video_duration.setRange(0.01, float("inf")); self.video_duration.setValue(float(self.profile.get('video_duration', 15)))
        self.video_duration.setDecimals(6);self.video_duration.setKeyboardTracking(False)
        self.video_duration.setSuffix(' seconds')
        self.video_duration.setToolTip('Maximum MiniMax group length; seconds and frames snap together to the nearest native 17n+5 frame boundary.')
        self.video_duration.setMaximum(2147483635/24)
        self.video_duration_frames=QSpinBox();self.video_duration_frames.setRange(5,2147483635)
        self.video_duration_frames.setSingleStep(17);self.video_duration.setSingleStep(17/24)
        self.video_duration_frames.setSuffix(' frames');self.video_duration_frames.setKeyboardTracking(False)
        duration_row=QHBoxLayout();duration_row.addWidget(self.video_duration);duration_row.addWidget(self.video_duration_frames)
        self.tabs.widget(1).layout().insertRow(5, 'Maximum group duration', duration_row)
        self.video_duration.valueChanged.connect(lambda _:self.sync_duration_limit(False))
        self.video_duration_frames.valueChanged.connect(lambda _:self.sync_duration_limit(True))
        self.sync_duration_limit(False)
        self.video_preview_mode = DirectorComboBox()
        self.video_preview_mode.addItem('Live latent estimate · no VAE decode', 'noisy')
        self.video_preview_mode.addItem('Denoised estimate · periodic VAE decode', 'denoised')
        self.video_preview_mode.setCurrentIndex(max(0, self.video_preview_mode.findData(self.profile.get('video_preview_mode', 'noisy'))))
        self.video_preview_mode.setToolTip('Live mode projects the sampler’s existing clean-latent estimate into approximate colors. It adds no model pass or VAE decode. Both modes preview the full clip. Denoised mode decodes the estimate and pauses sampling for the VAE.')
        self.tabs.widget(1).layout().insertRow(6, 'Video preview', self.video_preview_mode)
        self.video_preview_every = QSpinBox(); self.video_preview_every.setRange(1, 50)
        self.video_preview_every.setValue(int(self.profile.get('video_preview_every', 5)))
        self.video_preview_every.setEnabled(self.video_preview_mode.currentData() == 'denoised')
        self.video_preview_mode.currentIndexChanged.connect(lambda: self.video_preview_every.setEnabled(self.video_preview_mode.currentData() == 'denoised'))
        self.tabs.widget(1).layout().insertRow(7, 'Denoised preview every N steps', self.video_preview_every)
        tiny = ActionButton('Download TinyVAE · 22 MB')
        tiny.clicked.connect(lambda: self.setup('download', task='tiny'))
        self.tabs.widget(1).layout().insertRow(8, 'MiniMax H3', tiny)
        self.loras = {}
        if include_loras:
            for index, kind in ((1,'video'),(2,'image'),(3,'pony')):
                self.loras[kind] = LoraList(self.profile.get(kind+'_loras',[]),kind,owner,
                    lambda:Path(self.path_value('models_root')).expanduser()/'loras',
                    lambda:self.variant.currentData())
                self.tabs.widget(index).layout().addRow(self.loras[kind])
            self.variant.currentIndexChanged.connect(self.loras['image'].refresh)
        row = QHBoxLayout()
        self.scan_button = ActionButton('Find my model files'); self.scan_button.clicked.connect(self.scan)
        self.prepare = ActionButton('Prepare local engine'); self.prepare.clicked.connect(lambda: self.setup('install'))
        self.check = ActionButton('Check engine'); self.check.clicked.connect(lambda: self.setup('probe'))
        row.addWidget(self.scan_button); row.addWidget(self.prepare); row.addWidget(self.check); layout.addLayout(row)
        row = QHBoxLayout()
        self.task = DirectorComboBox()
        for label, key in [('Flux image models', 'image'), ('Pony Realism', 'pony'), ('MiniMax H3-Image', 'h3_image'), ('Video models', 'video'), ('Writing model', 'text'), ('Image upscaler', 'upscale')]: self.task.addItem(label, key)
        row.addWidget(self.task)
        self.assets = ActionButton('Get configuration files'); self.assets.clicked.connect(lambda: self.setup('assets'))
        self.download = ActionButton('Download model set…'); self.download.clicked.connect(self.confirm_download)
        row.addWidget(self.assets); row.addWidget(self.download); layout.addLayout(row)
        self.hf_token = QLineEdit(); self.hf_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.hf_token.setPlaceholderText('Optional Hugging Face token for gated models · kept for this dialog only')
        layout.addWidget(self.hf_token)
        self.status = QLabel('LoRAs are optional and loaded only when selected in Settings. 4B is the lower-memory image choice; model fit also depends on host RAM and canvas size.')
        self.status.setWordWrap(True); self.status.setTextFormat(Qt.TextFormat.PlainText); layout.addWidget(self.status)
        self.log = GenerationLog(); layout.addWidget(self.log)
        self.stop = ActionButton('Cancel preparation'); self.stop.clicked.connect(lambda: self.cancel.set()); self.stop.hide(); layout.addWidget(self.stop)
        self.links = QLabel('<a href="https://huggingface.co/Comfy-Org/MiniMax-H3">H3 Video</a> · '
            '<a href="https://huggingface.co/Comfy-Org/MiniMax-H3-Image">H3-Image</a> · '
            '<a href="https://huggingface.co/TheImposterImposters/PonyRealism-v2.2MainVAE">Pony Realism</a> · <a href="https://huggingface.co/black-forest-labs/FLUX.2-klein-base-4b-fp8">Flux 4B</a> · '
            '<a href="https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9b-fp8">Flux 9B</a> · '
            '<a href="https://huggingface.co/settings/tokens">Hugging Face tokens</a>')
        self.video_sage_attention=QCheckBox('Allow SageAttention')
        self.video_sage_attention.setChecked(bool(self.profile.get('video_sage_attention',True)))
        self.video_attention_mode=DirectorComboBox()
        for label,mode in (('Automatic','auto'),('PyTorch SDPA','torch'),('SageAttention','sage_attention'),
                           ('Flash Attention 2','flash_attention_2'),('Flash Attention 3','flash_attention_3'),
                           ('Flash Attention 4','flash_attention_4'),('xFormers','xformers')):
            self.video_attention_mode.addItem(label,mode)
        self.video_attention_mode.setCurrentIndex(max(0,self.video_attention_mode.findData(self.profile.get('video_attention_mode','auto'))))
        self.video_attention_mode.setToolTip('Video attention backend on the actual render host. Automatic selects an installed backend; explicit unavailable modes report an error before loading the model.')
        self.video_sage_attention.toggled.connect(lambda enabled:self.video_attention_mode.setCurrentIndex(0)
            if not enabled and self.video_attention_mode.currentData()=='sage_attention' else None)
        self.video_attention_mode.currentIndexChanged.connect(lambda _:self.video_sage_attention.setChecked(True)
            if self.video_attention_mode.currentData()=='sage_attention' else None)
        attention_row=QHBoxLayout();attention_row.setContentsMargins(0,0,0,0);attention_row.setSpacing(10)
        attention_row.addWidget(self.video_attention_mode,1);attention_row.addWidget(self.video_sage_attention)
        self.tabs.widget(1).layout().addRow('Attention',attention_row)
        self.links.setText(self.links.text().replace('<a ', '<a style="color:#80dfd2" '))
        self.links.setOpenExternalLinks(True); self.links.setWordWrap(True); layout.addWidget(self.links)
        layout.addStretch()

        self.update_path_defaults()
        for key, field in self.fields.items():
            if field.text() == field.placeholderText() and key not in self.inherited_paths:
                field.clear()
        for combo in (self.variant, self.video_variant, self.writer_repo):
            combo.currentTextChanged.connect(self.update_path_defaults)
        for key in self.inherited_paths.values():
            self.fields[key].textChanged.connect(self.update_path_defaults)

    inherited_paths = {'h3_image_encoder': 'video_encoder', 'h3_image_assets': 'video_assets'}

    def update_path_defaults(self):
        """Mirror the managed destinations in local_setup without probing files while typing."""
        from .local_h3_image import FILES
        models = self.model_dir
        h3 = models / 'MiniMax-H3'
        variant = self.variant.currentData()
        mode = self.video_variant.currentData()
        flux = models / f'Comfy-Org--flux2-klein-{variant[0]}B' / 'split_files'
        encoder = 'qwen_3_4b.safetensors' if variant == '4b' else 'qwen_3_8b_fp8mixed.safetensors'
        repo = self.writer_repo.currentText().strip() or self.base_paths['writer_repo']
        paths = dict(
            video_model=h3 / 'diffusion_models' / f'minimax_h3_{mode}_pruned_int8_convrot.safetensors',
            video_encoder=h3 / 'text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors',
            video_vae=h3 / 'vae/minimax_h3_video_vae_fp16.safetensors',
            audio_vae=h3 / 'vae/minimax_h3_audio_vae_fp32.safetensors',
            video_assets=models / 'h3-assets/Ref2VA/processor',
            tiny_vae_path=h3 / 'taeh3.pth',
            image_model=models / f'black-forest-labs--FLUX.2-klein-base-{variant}-fp8' /
                        f'flux-2-klein-base-{variant}-fp8.safetensors',
            image_encoder=flux / 'text_encoders' / encoder,
            image_vae=models / 'Comfy-Org--flux2-klein-4B/split_files/vae/flux2-vae.safetensors',
            image_assets=models / f'klein-{variant}-assets',
            llm_model=models / repo.replace('/', '--'),
            upscale_model=models / 'upscale/realesr-general-x4v3.pth',
        )
        paths.update({key: models / 'MiniMax-H3-Image' / name for key, name in FILES.items()})
        for key, source in self.inherited_paths.items():
            paths[key] = self.fields[source].text().strip() or paths[source]
        for key, field in self.fields.items():
            default = str(paths[key] if key in paths else self.base_paths[key])
            field.setPlaceholderText(default)
            field.setToolTip('Profile default · ' + default)

    def path_value(self, key):
        field = self.fields[key]
        return field.text().strip() or field.placeholderText()

    def sync_duration_limit(self,frames):
        from .local_generation import align_h3_frames,align_h3_count
        count=align_h3_count(self.video_duration_frames.value()) if frames else align_h3_frames(self.video_duration.value())
        with QSignalBlocker(self.video_duration),QSignalBlocker(self.video_duration_frames):
            self.video_duration.setValue(count/24)
            self.video_duration_frames.setValue(count)

    def value(self):
        return {**self.profile, **{k + '_loras': v.value() for k, v in self.loras.items()}, **{k: v.text().strip() if k in self.inherited_paths or k in ('upscale_model', 'tiny_vae_path') else self.path_value(k)
                    for k, v in self.fields.items()},
                'h3_image_reserve':self.h3_reserve.value(), 'h3_image_steps':self.h3_image_steps.value(),
                'h3_image_preview_tiny':self.h3_image_preview_tiny.isChecked(),
                'pony_cfg':self.pony_cfg.value(), 'pony_strength':self.pony_strength.value(), 'pony_inpaint_strength':self.pony_inpaint_strength.value(), 'pony_negative':self.pony_negative.text(), 'pony_preview_vae':self.pony_preview_vae.isChecked(), 'pony_preview_every':self.pony_preview_every.value(), 'upscale_tile':self.upscale_tile.value(), 'device': self.device.currentData(), 'offload': self.offload.isChecked(),
                'steps': self.steps.value(), 'preview_every': self.every.value(), 'image_preview_vae':self.image_preview_vae.isChecked(), 'flux_variant': self.variant.currentData(), 'image_variant': self.variant.currentData() if self.image_family.currentData()=='flux' else self.image_family.currentData(),
                'video_preview_mode': self.video_preview_mode.currentData(), 'video_preview_every': self.video_preview_every.value(),
                'video_attention_mode':self.video_attention_mode.currentData(), 'video_sage_attention':self.video_sage_attention.isChecked(),
                'video_steps': self.video_steps.value(), 'video_sampler': self.video_sampler.currentData(),
                'video_width': self.video_width.value(), 'video_height': self.video_height.value(), 'video_duration': self.video_duration.value(), 'video_max_frames':self.video_duration_frames.value(),
                'video_variant': self.video_variant.currentData(), 'video_seed': -1 if self.video_random_seed.isChecked() else self.video_seed.value(), 'writer_repo': self.writer_repo.currentText().strip()}

    def browse(self, key):
        if key in ('models_root', 'video_assets', 'h3_image_assets', 'image_assets', 'pony_assets', 'llm_model'):
            path = choose_directory(self, 'Choose folder', self.path_value(key))
        else:
            path = choose_document_open(self, 'Choose model file' if key != 'python' else 'Choose Python interpreter', self.path_value(key))
        if path: self.fields[key].setText(path)

    def scan(self):
        if self.busy or self.disposed: return
        self.serial += 1; serial = self.serial
        self.scan_button.setEnabled(False); self.status.setText('Finding model files…')
        def ready(result):
            if serial != self.serial: return
            self.scan_button.setEnabled(True)
            memory = result['gpu']; self.profile['vram_gb'] = memory['total_gb']
            variant = self.variant.currentData() if self.variant.currentData()=='pony' or self.fields['image_model'].text().strip() else recommended_variant(memory['total_gb'])
            self.variant.setCurrentIndex(self.variant.findData(variant))
            if not self.fields['llm_model'].text().strip(): self.writer_repo.setCurrentText(recommended_writer(memory['total_gb']))
            for key, paths in result['files'].items():
                if not paths or self.fields[key].text().strip(): continue
                preferred = [p for p in paths if (variant in Path(p).name.lower() if key == 'image_model' else
                             ('4b' if variant == '4b' else '8b') in Path(p).name.lower() if key == 'image_encoder' else True)]
                self.fields[key].setText((preferred or paths)[0])
            message = f'Found {sum(map(len, result["files"].values()))} model files. '
            if memory['total_gb']: message += f'GPU: {memory["total_gb"]:.0f} GB total, {memory["free_gb"]:.1f} GB free. Suggested image model: {variant.upper()}.'
            if 'fl2va' in self.fields['video_model'].text().lower():
                self.video_variant.setCurrentIndex(self.video_variant.findData('fl2va'))
            self.status.setText(message)
        def failed(message):
            if self.disposed or serial != self.serial: return
            self.scan_button.setEnabled(True); self.status.setText(message)
        self.owner.start_disk_job(scan_models, (self.path_value('models_root'),), ready, failed)

    def upscale_setup(self,kind):
        self.task.setCurrentIndex(self.task.findData('upscale'));self.setup(kind)

    def h3_download_clicked(self):
        self.task.setCurrentIndex(self.task.findData('h3_image'))
        self.confirm_download()

    def confirm_download(self):
        task = self.task.currentData()
        if task == 'upscale':self.setup('download');return
        estimate = {'h3_image': '22.15 GB for the H3-Image INT8 checkpoint and FP16 image VAE. An existing H3 text encoder is required', 'video': 'about 40 GB for the pruned checkpoint, NVFP4/AWQ encoder and VAEs',
                    'image': 'roughly 13–20 GB, depending on the selected model', 'pony': 'about 7 GB for Pony Realism', 'text': 'the selected writing model and its tokenizer files; the download can be several GB'}[task]
        if task == 'pony':
            estimate = 'about 7 GB for Pony Realism v2.2 and its configuration'
        answer = QMessageBox.question(self, 'Download local model set',
            f'Download {estimate} from Hugging Face? Existing matching files are reused. '
            'Some repositories require accepting their model license on Hugging Face first. '
            'Downloads and model use follow the linked model terms.')
        if answer == QMessageBox.StandardButton.Yes: self.setup('download')

    def setup(self, kind, task=None):
        if self.busy or self.disposed: return
        profile = self.value(); identity = self.runtime_identity()
        actual_task = task or self.task.currentData()
        if actual_task == 'image':profile['image_variant'] = self.variant.currentData()
        elif actual_task == 'pony':profile['image_variant'] = 'pony'
        fields_before = {key: field.text() for key, field in self.fields.items()}
        self.serial += 1; serial = self.serial
        if kind == 'install': profile['python'] = sys.executable
        self.busy = True; self.cancel = threading.Event(); self.stop.show()
        for button in (self.prepare, self.assets, self.download, self.scan_button, self.check, self.h3_prepare, self.h3_download, self.h3_tiny_download): button.setEnabled(False)
        self.status.setText('Preparing…'); self.log.clear(); self.stateChanged.emit()
        def current(): return not self.disposed and serial == self.serial
        def event(value):
            if not current(): return
            self.log.receive_event(value)
            if value.get('kind') == 'progress': self.status.setText(progress_text(value) + '\n' + value.get('message', ''))
        def ready(value):
            if not current(): return
            for key, path in value.get('profile_changes', {}).items():
                if key in self.fields and self.fields[key].text() == fields_before[key]: self.fields[key].setText(path)
            expected = (value.get('profile_changes', {}).get('python', identity[0]), profile['device'])
            if (kind in ('install', 'probe') and expected == self.runtime_identity()
                    and profile.get('video_sage_attention',True)==self.video_sage_attention.isChecked()):
                self.verified_engine = expected;self.remember_verification(expected,True)
            self.status.setText(value.get('message', 'Ready.')); finish()
        def fail(message):
            if not current(): return
            if kind in ('install', 'probe'):
                self.verified_engine = None;self.remember_verification(identity,False)
            self.status.setText(str(message)); self.log.receive_event({'kind': 'error', 'message': str(message)}); finish()
        def finish():
            self.busy = False; self.stop.hide()
            for button in (self.prepare, self.assets, self.download, self.scan_button, self.check, self.h3_prepare, self.h3_download, self.h3_tiny_download): button.setEnabled(True)
            self.stateChanged.emit()
        request = {'kind': kind, 'profile': profile, 'task': task or self.task.currentData(),
                   'video_variant': self.video_variant.currentData(), 'hf_token': '' if task == 'tiny' else self.hf_token.text().strip()}
        self.owner.start_disk_job(run_request, (request, None, self.cancel), ready, fail, progress=event)

    def verification_stamp(self,identity):
        try:
            stat=Path(identity[0]).stat();return [stat.st_size,stat.st_mtime_ns,'sage-dependency-v1',self.video_sage_attention.isChecked() if identity[1]=='cuda' else False]
        except OSError:return None

    def cached_verification(self):
        identity=self.runtime_identity()
        try:records=json.loads(self.owner.settings.value('local_engine_verifications','[]'))
        except (ValueError,TypeError):return None
        return identity if isinstance(records,list) and any(isinstance(record,dict) and record.get('identity')==list(identity) and record.get('stamp')==self.verification_stamp(identity) for record in records) else None

    def remember_verification(self,identity,success):
        try:records=json.loads(self.owner.settings.value('local_engine_verifications','[]'))
        except (ValueError,TypeError):records=[]
        records=[record for record in records if isinstance(record,dict) and record.get('identity')!=list(identity)] if isinstance(records,list) else []
        if success:records.append(dict(identity=list(identity),stamp=self.verification_stamp(identity)))
        self.owner.settings.setValue('local_engine_verifications',json.dumps(records[-24:]));self.owner.settings.sync()

    def runtime_identity(self):
        python=self.path_value('python')
        return (str(Path(python).expanduser().absolute()) if python else ''),self.device.currentData()

    def dispose(self):
        self.disposed = True; self.serial += 1; self.cancel.set()



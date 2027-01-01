"""Defaults for the group-header insertion command."""
from PySide6.QtWidgets import QComboBox, QFormLayout, QGroupBox, QSpinBox

from .blend_timing import FPS
from .extension_timeline import BlendControl


def defaults(settings, definitions):
    models = {key: spec for key, spec in definitions.items()
              if spec.get('engine') in ('minimax_frames', 'minimax_references')}
    preferred = 'minimax_official_skill_reference'
    key = settings.value('empty_group/model', preferred, str)
    if key not in models:
        key = preferred if preferred in models else next(
            (k for k, d in models.items() if d['engine'] == 'minimax_references'), next(iter(models), None))
    mode = settings.value('empty_group/blend', 'perceptual_crossfade', str)
    if mode not in BlendControl.names:
        mode = 'perceptual_crossfade'
    seconds = max(1, min(15, settings.value('empty_group/seconds', 13, int)))
    count = max(1, min(seconds * FPS, settings.value('empty_group/count', 1, int)))
    frames = max(0, min(seconds * FPS, settings.value('empty_group/frames', 11, int)))
    return models, key, mode, seconds, count, frames


class EmptyGroupSettings(QGroupBox):
    def __init__(self, settings, definitions):
        super().__init__('New empty project groups')
        form = QFormLayout(self)
        models, key, mode, seconds, count, frames = defaults(settings, definitions)
        self.model = QComboBox()
        for ident, spec in models.items():
            self.model.addItem(spec.get('name') or ident, ident)
        self.model.setCurrentIndex(self.model.findData(key))
        form.addRow('Workspace', self.model)
        self.seconds = QSpinBox()
        self.seconds.setRange(1, 15)
        self.seconds.setSuffix(' s')
        self.seconds.setValue(seconds)
        form.addRow('Total duration', self.seconds)
        self.count = QSpinBox()
        self.count.setRange(1, seconds * FPS)
        self.count.setValue(count)
        form.addRow('Segments', self.count)
        self.blend = QComboBox()
        for ident, label in BlendControl.names.items():
            self.blend.addItem(label, ident)
        self.blend.setCurrentIndex(self.blend.findData(mode))
        form.addRow('Incoming blend', self.blend)
        self.frames = QSpinBox()
        self.frames.setRange(0, seconds * FPS)
        self.frames.setValue(frames)
        form.addRow('Overlap (frames)', self.frames)
        self.seconds.valueChanged.connect(lambda n: self.count.setMaximum(n * FPS))
        self.seconds.valueChanged.connect(lambda n: self.frames.setMaximum(n * FPS))
        self.blend.currentIndexChanged.connect(lambda: self.frames.setEnabled(self.blend.currentData() != 'cut'))
        self.frames.setEnabled(mode != 'cut')

    def save(self, settings):
        for name, control in [('model', self.model), ('blend', self.blend)]:
            if control.currentData():
                settings.setValue('empty_group/' + name, control.currentData())
        for name, control in [('seconds', self.seconds), ('count', self.count), ('frames', self.frames)]:
            settings.setValue('empty_group/' + name, control.value())

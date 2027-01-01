"""Model-specific, user-editable prompt snippets. Keep drafts local to Settings."""
from .director_controls import ActionButton, DirectorComboBox
from .menu_strings import MENU_TEXT
import json
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPlainTextEdit, QPushButton, QVBoxLayout, QWidget)

# Indices follow settings_design.SECTIONS, including the audio pages.
MODELS = {1: 'video', 2: 'flux', 3: 'pony', 4: 'writing', 6: 'h3_image',
          7: 'dialog', 8: 'foley', 9: 'music'}
# These ship separately so existing customized libraries can pick up the new rows once.
H3_DETAIL_TEMPLATES = [
    ('Clean background plate',
     'Create an empty background plate from <Picture 1>. Remove the characters, foreground props and their '
     'cast shadows and reflections. Reconstruct the revealed surfaces along existing perspective lines. '
     'Retain permanent scenery, ambient shadows, lens distortion, framing, grain and the original color grade.'),
    ('Clean foreground plate',
     'Isolate the foreground subjects and anything they hold in <Picture 1>. Replace the scenery with a uniform '
     'neutral gray matte, including gaps between limbs. Keep the original silhouettes, fine hair and fur edges, '
     'motion blur, subject lighting and color grade. Keep the same pixel positions and scale. Avoid edge halos.'),
    ('Swap character body part',
     'Replace only the foreground character’s right hand in <Picture 1> with the corresponding hand from '
     '<Picture 2>. Follow the donor’s anatomy and surface detail. Fit it to the existing joint, pose, scale, '
     'perspective and contact points. Blend the boundary naturally with continuous skin or fur and matching '
     'shadows. Keep the face, other limbs, clothing, background and color grade of <Picture 1> unchanged.'),
    ('Adjust camera angle',
     'Move the camera 30 degrees to camera right around the main subject in <Picture 1>, at the same height '
     'and distance. Keep the lens and subject scale consistent. Show natural parallax and reconstruct newly '
     'visible surfaces. Hold the exact moment, pose, gaze, lighting direction, exposure and color grade.'),
    ('Cinematic vanity shot · shallow DOF',
     'Give <Picture 1> a cinematic 4K beauty-shot finish. Focus precisely on the nearest eye, lashes and '
     'fine strands along the face. Let a shallow depth of field fall off smoothly into soft optical bokeh. '
     'Shape the existing key light into subtle volumetric god rays catching a few drifting dust motes. '
     'Keep the air clear over the face and preserve shadow detail, skin tones, original color grade and framing.'),
    ('Restore focus after repeated edits',
     'Restore <Picture 1> as a clean, finely resolved cinematic 4K still. Keep the latest composition, anatomy, '
     'expression and all intentional edits exactly in place. Correct accumulated softness and smeared edges on '
     'the subject. Resolve eyes, whiskers, individual hairs and fabric weave using the visible contours. '
     'Maintain natural lens falloff and intentional motion blur. Preserve the original color grade, white balance, '
     'exposure, contrast and grain. Avoid halos, doubled edges, waxy smoothing and invented markings.'),
    ('Recover detail from a sharper original',
     'Keep <Picture 1> as the final scene, including its current character design, pose, framing and edits. '
     'Use <Picture 2> only as a sharpness and texture reference for matching surfaces. Recover fine detail '
     'lost through repeated edits without copying the earlier composition or reverting changes. Keep edges '
     'clean and natural, preserve the focal plane, and match the color grade and exposure of <Picture 1> exactly.'),
    ('Fine skin and fur · 4K detail',
     'Enhance only in-focus surface detail in <Picture 1> for a natural cinematic 4K finish. Resolve subtle '
     'pores, fine facial hairs and soft skin highlights. Where fur is present, separate guard hairs from the '
     'undercoat and follow the local growth direction, density and markings. Preserve the transition between '
     'skin and fur, catchlights and fine whiskers. Keep the original color grade, light, identity and depth '
     'of field. Avoid crunchy sharpening, plastic skin and added noise.'),
]
H3_DETAIL_KEY = 'boilerplate/h3_detail_templates_v1'

EXAMPLES = {
    'h3_image': [
        ('Character replacement', 'Replace the foreground character in <Picture 1> with the person from <Picture 2>. Match their facial proportions, complexion, hairline and hairstyle. Keep the pose, gaze, expression and wardrobe from <Picture 1>. Match the direction and softness of the light across the face and neck. Preserve the framing, background and everyone else.'),
        ('Wardrobe transfer', 'Dress the central figure in <Picture 1> in the outfit from <Picture 2>. Follow the cut, fabric weave and fastenings of the reference. Fit the seams and folds to the existing pose, with natural contact shadows under the arms. Keep the face, hands, body proportions and setting unchanged.'),
        ('Prop replacement', 'Replace the object in the foreground hand in <Picture 1> with the object shown in <Picture 2>. Keep its distinctive silhouette and surface finish. Match the grip, perspective and focus distance. Let the fingers overlap it naturally and preserve the scene beyond the hand.'),
        ('Match color and lighting', 'Relight <Picture 1> using the key light direction, shadow density and color palette of <Picture 2>. Preserve the original geometry, skin detail and camera position. Retain the subjects and scenery of <Picture 1> throughout.'),
        ('Clean background', 'Remove the distracting objects behind the main subject in <Picture 1>. Continue the surrounding textures and perspective lines through the cleared area. Preserve fine hair edges, cast shadows and the original depth of field.'),
        *H3_DETAIL_TEMPLATES,
    ],
    'flux': [
        ('Character replacement', 'Replace the foreground character in the source image with the person in the reference image. Carry over the face shape, hair and distinguishing features. Keep the original gesture, eyeline and clothing. Match the existing light and lens perspective. Leave all other people and the background unchanged.'),
        ('Product placement', 'Place the product from the reference image on the near edge of the table in the source image. Preserve its proportions, materials and lettering. Match the table perspective and add a subtle reflection and a grounded contact shadow. Keep the rest of the scene intact.'),
        ('Editorial portrait', 'A candid editorial portrait beside a north-facing window. Soft side light reveals fine skin texture and individual strands of hair. Frame at eye level with a 50 mm lens, a quiet slate backdrop and restrained, warm highlights.'),
    ],
    'pony': [
        ('Character portrait', 'solo, character portrait, three-quarter view, direct gaze, weathered leather jacket, loose hair strands, soft window light, warm rim light, shallow depth of field, muted teal background'),
        ('Establishing shot', 'wide shot, lone traveler, hilltop silhouette, terraced city below, illuminated windows, atmospheric perspective, blue hour, layered clouds, cinematic composition'),
    ],
    'video': [
        ('Slow push in', 'Begin in a steady medium shot. As the subject lifts their gaze, move slowly forward to a close-up. Keep the eyes in focus and let the background soften. Ease to a stop and hold the final expression.'),
        ('Tracking shot', 'Track beside the walking subject at shoulder height. Match their pace, keeping their profile in the left third of frame. Foreground columns pass close to the lens while the distant skyline drifts slowly behind them.'),
    ],
    'writing': [('Continuity pass', 'Preserve the established characters, setting and timing. Clarify the visible action in each shot and carry the final pose and direction of movement into the next shot.')],
    'dialog': [('Quiet reveal', 'I thought the house was empty. Then I heard someone upstairs playing our song.')],
    'foley': [('Footsteps on gravel', 'A single pair of heavy boots walks across damp gravel, slows, then stops. Close, dry crunches with a faint cloth rustle between steps. Quiet outdoor ambience.')],
    'music': [('Instrumental underscore', 'Intimate instrumental underscore with felt piano, muted strings and a soft brushed pulse. Begin sparsely, build to a gentle swell, then resolve into a quiet sustained chord.')],
}


def templates(settings, model):
    try:
        rows = json.loads(settings.value('boilerplate/' + model, 'null'))
        if isinstance(rows, list) and all(isinstance(row, list) and len(row) == 2
                                         and all(isinstance(v, str) for v in row) for row in rows):
            if model == 'h3_image' and not settings.value(H3_DETAIL_KEY, False, bool):
                names = {name.strip().casefold() for name, _ in rows}
                rows.extend([name, text] for name, text in H3_DETAIL_TEMPLATES if name.casefold() not in names)
            return rows
    except (ValueError, TypeError):
        pass
    return [list(row) for row in EXAMPLES[model]]


class TemplatePage(QWidget):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.drafts = {}
        self.model = None
        layout = QVBoxLayout(self)
        self.heading = QLabel()
        self.heading.setObjectName('settingsSectionTitle')
        layout.addWidget(self.heading)
        row = QHBoxLayout()
        self.list = DirectorComboBox()
        self.list.setAccessibleName('Boilerplate template')
        self.list.setMinimumWidth(100)
        self.list.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.list, 1)
        for label, slot in [('New', self.add), ('Remove', self.remove), ('Reset examples', self.reset)]:
            button = ActionButton(label)
            button.clicked.connect(slot)
            row.addWidget(button)
        layout.addLayout(row)
        self.name = QLineEdit()
        self.name.setPlaceholderText('Template name')
        layout.addWidget(self.name)
        self.body = QPlainTextEdit()
        self.body.setPlaceholderText('Write the text to insert into the prompt…')
        layout.addWidget(self.body, 1)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setTextFormat(Qt.PlainText)
        layout.addWidget(self.hint)
        self.list.currentIndexChanged.connect(self.load)
        self.name.textEdited.connect(self.update_name)
        self.body.textChanged.connect(self.update_body)

    def show_model(self, model, label):
        self.model = model
        if model not in self.drafts:
            self.drafts[model] = templates(self.settings, model)
        self.rows = self.drafts[model]
        self.heading.setText(label + '  /  Boilerplate templates')
        hint = {'h3_image': 'Use <Picture 1> for the source and <Picture 2> for the uploaded reference. Choose the picture when inserting. Explicit multi-picture instructions keep their numbering.',
                'flux': 'Use “the source image” and “the reference image” to distinguish the two inputs.',
                'pony': 'Pony uses text tags and the source image.'}.get(model, '')
        self.hint.setText((hint + ' Save settings to make these templates available in the prompt menu.').strip())
        self.refresh()

    def refresh(self, index=0):
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems([name or 'Untitled' for name, _ in self.rows])
        self.list.setCurrentIndex(min(index, len(self.rows)-1))
        self.list.blockSignals(False)
        self.load(self.list.currentIndex())

    def load(self, index):
        name, body = self.rows[index] if index >= 0 else ('', '')
        self.name.setEnabled(index >= 0)
        self.body.setEnabled(index >= 0)
        self.name.setText(name)
        self.body.blockSignals(True)
        self.body.setPlainText(body)
        self.body.blockSignals(False)

    def update_name(self, name):
        i = self.list.currentIndex()
        self.rows[i][0] = name
        self.list.setItemText(i, name or 'Untitled')

    def update_body(self):
        self.rows[self.list.currentIndex()][1] = self.body.toPlainText()

    def add(self):
        self.rows.append(['New template', ''])
        self.refresh(len(self.rows)-1)
        self.name.setFocus()
        self.name.selectAll()

    def remove(self):
        if self.rows:
            i = self.list.currentIndex()
            self.rows.pop(i)
            self.refresh(i)

    def reset(self):
        from PySide6.QtWidgets import QMessageBox
        if QMessageBox.question(self, 'Reset examples', 'Replace this model’s templates with the original examples?') == QMessageBox.Yes:
            self.rows[:] = [list(row) for row in EXAMPLES[self.model]]
            self.refresh()

    def save(self):
        for model, rows in self.drafts.items():
            if rows != templates(self.settings, model) or (
                    model == 'h3_image' and not self.settings.value(H3_DETAIL_KEY, False, bool)):
                if model == 'h3_image':
                    self.settings.setValue(H3_DETAIL_KEY, True)
                self.settings.setValue('boilerplate/' + model, json.dumps(rows, ensure_ascii=False))


def insert(editor, text):
    cursor = editor.textCursor()
    if editor.isReadOnly() or not editor.isEnabled():
        return
    if hasattr(editor, 'can_replace') and not editor.can_replace(cursor):
        return
    if not cursor.hasSelection():
        if not cursor.atBlockStart() and not editor.document().characterAt(cursor.position()-1).isspace():
            text = ' ' + text
        if not cursor.atBlockEnd() and not editor.document().characterAt(cursor.position()).isspace():
            text += ' '
    cursor.insertText(text)
    editor.setTextCursor(cursor)
    editor.setFocus()


def insert_button(settings, editor, models, *, dialog=None, compact=False):
    button = ActionButton('Insert template', compact=True) if dialog else QPushButton('Templates' if compact else 'Insert template')
    button.setAccessibleName('Insert prompt template')
    button.setToolTip('Insert a template at the cursor or replace selected text')
    menu = QMenu(button)
    menu.setToolTipsVisible(True)
    button.setMenu(menu)

    def action(parent, title, text, available=True):
        item = parent.addAction(title.replace('&', '&&'))
        item.setToolTip(text)
        item.setEnabled(available and bool(text.strip()))
        item.triggered.connect(lambda: insert(editor(), text))

    def populate():
        menu.clear()
        target = editor()
        if (not target.isEnabled() or target.isReadOnly() or
                (hasattr(target, 'can_replace') and not target.can_replace(target.textCursor()))):
            menu.addAction(MENU_TEXT['application_place_the_cursor_in_an_editable_prompt']).setEnabled(False)
            return
        refs = dialog.reference_spec() if dialog else []
        if dialog and dialog.h3_image:
            pictures = menu.addMenu(MENU_TEXT['application_insert_picture_reference'])
            action(pictures, 'Picture 1 · Source', '<Picture 1>')
            for i, ref in enumerate(refs, 2):
                action(pictures, f"Picture {i} · {Path(ref['path']).name}", f'<Picture {i}>')
            menu.addSeparator()
        for model, label in models:
            parent = menu.addMenu(label) if len(models) > 1 else menu
            rows = templates(settings, model)
            if not rows:
                parent.addAction(MENU_TEXT['application_add_templates_in_local_models']).setEnabled(False)
            for name, text in rows:
                name = name.strip() or 'Untitled'
                if dialog and model == 'h3_image':
                    numbers = {int(n) for n in re.findall(r'<Picture (\d{1,2})>', text)} - {1}
                    if numbers == {2} and len(refs) > 1:
                        choices = parent.addMenu(name)
                        for i, ref in enumerate(refs, 2):
                            action(choices, f"Picture {i} · {Path(ref['path']).name}",
                                   text.replace('<Picture 2>', f'<Picture {i}>'))
                        continue
                    missing = max(numbers, default=1) > len(refs)+1
                else:
                    missing = bool(dialog and model == 'flux' and 'reference image' in text.lower() and not refs)
                action(parent, name + (' · Add reference first' if missing else ''), text, not missing)
    menu.aboutToShow.connect(populate)
    return button

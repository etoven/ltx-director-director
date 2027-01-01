"""Crop-first image operations with the existing paragraph diff approval controls."""
import copy
import math
from pathlib import Path
from PySide6.QtCore import Qt, QRectF, Signal, QTimer
from PySide6.QtGui import QColor,QImage,QPainter,QPen
from .director_dialog import DirectorDialog
from PySide6.QtWidgets import (QVBoxLayout,QHBoxLayout,QFormLayout,QWidget,QLabel,
    QSpinBox,QPushButton,QCheckBox,QTextEdit,QComboBox)
from .diff_review import ParagraphDiffReview

from .image_edit_refine import DEFAULT_REFINEMENT


def preview_source(segment, archive_source, source_digest, project_id=None):
    from .models import Segment
    from .project_archive import materialize_source
    from PIL import Image,ImageOps
    from io import BytesIO
    item=Segment.from_dict(segment)
    if archive_source:item._archive_source=tuple(archive_source)
    if source_digest:item._media_digest=source_digest
    from .media import store_project_media
    from .project_paths import assets,library
    root=assets(library(),project_id) if project_id else library()/'Unassigned'/'Assets'
    path=str(store_project_media(materialize_source(item),root/'Images'))
    with Image.open(path) as source:
        image=ImageOps.exif_transpose(source).convert('RGBA');size=image.size
        image.thumbnail((2048,1536),Image.Resampling.LANCZOS)
        output=BytesIO();image.save(output,'PNG')
    return size,output.getvalue(),path


def reference_preview(path, project_id):
    """Import on the disk worker before exposing the reference to a job."""
    from io import BytesIO
    from PIL import Image, ImageOps
    from .media import store_project_media_stream
    from .project_paths import assets, library
    from .revision_store import lock

    root = assets(library(), project_id) if project_id else library()/'Unassigned'/'Assets'
    directory = (root/'References').resolve()
    path = Path(path).resolve(strict=True)
    with path.open('rb') as stream:
        with Image.open(stream) as source:
            image = ImageOps.exif_transpose(source).convert('RGBA')
            image.thumbnail((208, 176), Image.Resampling.LANCZOS)
        if not path.is_relative_to(directory):
            stream.seek(0)
            with lock(directory):
                path = store_project_media_stream(stream, directory, path.name)
    output = BytesIO()
    image.save(output, 'PNG')
    return str(path), output.getvalue()


def load_saved_mask(path,size):
    from PIL import Image
    from io import BytesIO
    with Image.open(path) as image:
        mask=image.convert('L')
        if mask.size!=tuple(size):raise ValueError('The saved mask dimensions do not match the original input image.')
        painted=mask.getbbox() is not None;data=BytesIO();mask.save(data,'PNG')
    return QImage.fromData(data.getvalue()).convertToFormat(QImage.Format.Format_Grayscale8),painted


class CropPreview(QWidget):
    fit_padding = 8
    changed=Signal()
    def __init__(self):
        super().__init__();self.setMinimumSize(320,180);self.image=QImage();self.crop=QRectF(0,0,1,1)
        self.locked=True;self.drag=None;self.source_size=(1,1)
    def image_rect(self):
        if self.image.isNull():return QRectF()
        pad = self.fit_padding
        area=QRectF(self.rect()).adjusted(pad,pad,-pad,-pad);ratio=self.image.width()/self.image.height()
        width=min(area.width(),area.height()*ratio);height=width/ratio
        return QRectF(area.center().x()-width/2,area.center().y()-height/2,width,height)
    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor('#101820'))
        rect=self.image_rect()
        if rect.isEmpty():return
        p.drawImage(rect,self.image)
        box=QRectF(rect.left()+self.crop.left()*rect.width(),rect.top()+self.crop.top()*rect.height(),self.crop.width()*rect.width(),self.crop.height()*rect.height())
        p.setPen(QPen(QColor('#68d9e6'),2));p.drawRect(box)
        for point in (box.topLeft(),box.topRight(),box.bottomLeft(),box.bottomRight()):p.fillRect(QRectF(point.x()-4,point.y()-4,8,8),QColor('#68d9e6'))
        p.setPen(QPen(QColor(255,255,255,90),1))
        for n in (1,2):
            x=box.left()+box.width()*n/3;y=box.top()+box.height()*n/3
            p.drawLine(round(x),round(box.top()),round(x),round(box.bottom()));p.drawLine(round(box.left()),round(y),round(box.right()),round(y))
    def crop_hit(self,point):
        rect=self.image_rect()
        if rect.isEmpty():return None
        c=self.crop;box=QRectF(rect.x()+c.x()*rect.width(),rect.y()+c.y()*rect.height(),c.width()*rect.width(),c.height()*rect.height())
        from PySide6.QtCore import QPointF
        handles=(('lt',box.topLeft()),('rt',box.topRight()),('lb',box.bottomLeft()),('rb',box.bottomRight()),
                 ('l',QPointF(box.left(),box.center().y())),('r',QPointF(box.right(),box.center().y())),
                 ('t',QPointF(box.center().x(),box.top())),('b',QPointF(box.center().x(),box.bottom())))
        hits=[(math.hypot(point.x()-p.x(),point.y()-p.y()),key) for key,p in handles]
        distance,key=min(hits)
        if distance<=16:return key
        if box.top()-12<=point.y()<=box.bottom()+12:
            if abs(point.x()-box.left())<=12:return 'l'
            if abs(point.x()-box.right())<=12:return 'r'
        if box.left()-12<=point.x()<=box.right()+12:
            if abs(point.y()-box.top())<=12:return 't'
            if abs(point.y()-box.bottom())<=12:return 'b'
        return 'move' if box.contains(point) else None
    def mousePressEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton:return
        edges=self.crop_hit(event.position())
        if edges is None:return
        rect=self.image_rect();x=max(0,min(1,(event.position().x()-rect.x())/rect.width()));y=max(0,min(1,(event.position().y()-rect.y())/rect.height()))
        self.drag=(x,y,QRectF(self.crop),edges);event.accept()
    def mouseMoveEvent(self,event):
        if not self.drag:return
        rect=self.image_rect();x=max(0,min(1,(event.position().x()-rect.left())/rect.width()));y=max(0,min(1,(event.position().y()-rect.top())/rect.height()))
        sx,sy,before,edges=self.drag;dx=x-sx;dy=y-sy
        l,t,r,b=before.left(),before.top(),before.right(),before.bottom()
        if edges=='move':
            l=max(0,min(1-before.width(),l+dx));t=max(0,min(1-before.height(),t+dy));r=l+before.width();b=t+before.height()
        else:
            if 'l' in edges:l=max(0,min(r-.01,l+dx))
            if 'r' in edges:r=min(1,max(l+.01,r+dx))
            if 't' in edges:t=max(0,min(b-.01,t+dy))
            if 'b' in edges:b=min(1,max(t+.01,b+dy))
            if self.locked:
                ratio=before.width()/before.height()
                width=r-l;height=b-t
                if edges in ('t','b'):width=height*ratio
                else:height=width/ratio
                scale=min(1,1/max(width,.001),1/max(height,.001));width*=scale;height*=scale
                l=max(0,r-width) if 'l' in edges else min(l,1-width)
                t=max(0,b-height) if 't' in edges else min(t,1-height)
                r=l+width;b=t+height
        self.crop=QRectF(l,t,r-l,b-t);self.update();self.changed.emit()
    def mouseReleaseEvent(self,event):self.drag=None


class ImageOperationDialog(DirectorDialog):
    def __init__(self,owner,segment,mode='edit',scale=4,*,input_segment=None,editor_spec=None,catalog_entry=None,family=None):
        from .image_editor_design import icon
        source = input_segment or segment
        title = 'Edit Image' if mode == 'edit' else 'Upscale Image'
        super().__init__(owner, title, Path(source.media_path or '').name or segment.name,
                         artwork=icon(2 if mode == 'edit' else 6), name='fluxImageEditor')
        self.owner=owner;self.segment=copy.deepcopy(segment);self.mode=mode;self.upscale_factor=scale
        self.input_segment=copy.deepcopy(source)
        self.catalog_entry=copy.deepcopy(catalog_entry)
        self.saved_editor_spec=copy.deepcopy(editor_spec or {});self.restore_failed=False
        from .local_generation import load_profile
        network = getattr(owner, 'network_render', None)
        target = network.target if mode == 'edit' and network else None
        self.edit_host = (target or {}).get('url')
        saved = self.saved_editor_spec.get('image_selection', {})
        self.image_library = network.client_profile('image') if target else load_profile(owner.settings)
        from .local_generation import flux_edit_variant
        previous = saved.get('image_variant')
        if family or previous:
            choice = family or previous
            pony = choice == 'pony'
            variant = choice if choice in ('pony', 'h3_image') else flux_edit_variant(self.image_library)
            self.image_library['image_variant'] = variant
            if previous and previous != variant:
                saved = {}
                self.saved_editor_spec.pop('cfg', None)
                if 'h3_image' in (previous, variant):
                    self.saved_editor_spec.pop('steps', None)
                from .pony_image import PREAMBLE
                text = self.saved_editor_spec.get('instruction', '')
                if pony and not text.startswith(PREAMBLE):
                    self.saved_editor_spec['instruction'] = PREAMBLE + text
                elif not pony:
                    self.saved_editor_spec['instruction'] = text.removeprefix(PREAMBLE)
        if target:
            self.image_library.update(image_loras=[], pony_loras=[])
        self.edit_profile = {**self.image_library, **saved}
        self.h3_image = mode == 'edit' and self.edit_profile.get('image_variant') == 'h3_image'
        if self.h3_image:
            self.edit_profile.update(image_loras=[], pony_loras=[])
        self.edit_profile["_restore_loras"] = bool(saved)
        if not target and not self.h3_image:
            for key in ('image_loras', 'pony_loras'):
                if any(r['path'].startswith('/@director-host/') for r in saved.get(key, [])):
                    self.edit_profile[key] = self.image_library.get(key, [])
        self.project=(owner.current_project_id,owner.project_type);self.serial=0;self.disposed=False;self.busy=False;self.reference_serial=0
        self.reference_pending=False
        from .image_editor_design import build
        build(self)
        def ready(result):
            if self.disposed:return
            size,data,path=result
            from .project_archive import clear_archived_source
            clear_archived_source(self.input_segment)
            self.input_segment.media_path=self.input_segment.preview_path=path
            self.preview.image=QImage.fromData(data);self.preview.source_size=size
            from math import gcd
            divisor=gcd(*size);self.source_label.setText(f'{size[0]} × {size[1]} px ({size[0]//divisor}:{size[1]//divisor})')
            if self.mode=='edit':
                for control in self.mask_controls:control.setEnabled(True)
                if self.keep_aspect.isChecked():self.set_output_ratio()
            self.sync_crop();self.preview.fit();self.restore_editor();self.sync_buttons()
        def failed(message):
            if not self.disposed:self.status.setText(str(message))
        owner.start_disk_job(preview_source,(self.input_segment.to_dict(),getattr(self.input_segment,'_archive_source',None),getattr(self.input_segment,'_media_digest',''),self.project[0]),ready,failed)
    def set_tool(self,tool):
        self.preview.tool=tool
        self.preview.setCursor(Qt.CursorShape.OpenHandCursor if tool=='move' else Qt.CursorShape.CrossCursor if tool in ('brush','eraser','selection','picker','zoom') else Qt.CursorShape.ArrowCursor)
        if tool in self.tool_buttons:self.tool_buttons[tool].setChecked(True)
        if self.mode=='edit':
            self.mask_mode.blockSignals(True);self.mask_mode.setCurrentIndex(self.mask_mode.findData(tool));self.mask_mode.blockSignals(False)
            if tool in ('brush','eraser','selection'):self.use_mask.setChecked(True)
    def history_changed(self):
        self.undo.setEnabled(bool(self.preview._undo));self.redo.setEnabled(bool(self.preview._redo))
        self.keep_aspect.blockSignals(True);self.keep_aspect.setChecked(self.preview.locked);self.keep_aspect.blockSignals(False)
    def color_picked(self,color):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(color);self.color_label.setText(f'{color.upper()} · copied to clipboard')
        self.color_label.setStyleSheet(f'color:{color};');self.color_label.show()
    def reset_all(self):
        self.preview.checkpoint();self.preview.crop=QRectF(0,0,1,1);self.preview.locked=True
        self.preview.native_mask=None;self.preview.overlay=None;self.preview.has_paint=False;self.preview.mask_enabled=False;self.preview.mask_revision+=1
        self.keep_aspect.blockSignals(True);self.keep_aspect.setChecked(True);self.keep_aspect.blockSignals(False)
        self.crop_preset.blockSignals(True);self.crop_preset.setCurrentIndex(0);self.crop_preset.blockSignals(False);self.update_crop_ratio_buttons()
        self.preview.fit();self.sync_crop()
        if self.mode=='edit':self.mask_changed()
    def update_crop_ratio_buttons(self,*_):
        if not hasattr(self,'ratio_buttons'):return
        for name,button in self.ratio_buttons.items():
            button.setChecked(self.crop_preset.currentText()==name)

    def choose_crop_ratio(self,name):
        index=self.crop_preset.findText(name)
        if index>=0:
            if self.crop_preset.currentIndex()==index:
                self.preset_changed()
            else:
                self.crop_preset.setCurrentIndex(index)
        self.update_crop_ratio_buttons()

    def update_output_readout(self):
        if not hasattr(self,'output_readout'):return
        width,height=self.resolution.current_size
        self.output_readout.setText(f'{width} × {height} ({width*height/1_000_000:.2f} MP)')

        if self.h3_image:
            left, top, right, bottom = self.crop_pixels()
            w, h = right - left, bottom - top
            valid = 256 <= min(w, h) and max(w, h) <= 4096
            self.match_crop.setEnabled(valid and (w, h) != (width, height))
            self.match_crop.setText(f'Match source crop · {w} × {h}' if valid else 'Match source crop')
            self.match_crop.setToolTip(
                'Use the cropped source dimensions to avoid losing detail between edits. Check GPU memory before generating.'
                if valid else 'The source crop must be between 256 and 4096 pixels per side.')

    def match_crop_size(self):
        left, top, right, bottom = self.crop_pixels()
        self.output_changed(right - left, bottom - top)

    def apply_output_readout(self):
        import re
        match=re.match(r'^\s*(\d+)\s*[xX×]\s*(\d+)',self.output_readout.text())
        if match:
            width,height=map(int,match.groups())
            if 256<=width<=4096 and 256<=height<=4096:
                self.output_changed(round(width/2)*2,round(height/2)*2)
        self.update_output_readout()

    def preset_changed(self):
        if self.preview.image.isNull():return
        self.preview.checkpoint();ratio=self.crop_preset.currentData();locked=ratio is not False
        self.keep_aspect.blockSignals(True);self.keep_aspect.setChecked(locked);self.keep_aspect.blockSignals(False);self.preview.locked=locked
        if ratio:
            sw,sh=self.preview.source_size;normalized=(ratio[0]/ratio[1])/(sw/sh)
            width=min(1,normalized);height=width/normalized
            c=self.preview.crop;left=max(0,min(1-width,c.center().x()-width/2));top=max(0,min(1-height,c.center().y()-height/2))
            self.preview.crop=QRectF(left,top,width,height)
        elif ratio is None:self.preview.crop=QRectF(0,0,1,1)
        self.sync_crop();self.preview.update()
    def load_reference(self,path):
        if self.mode!='edit' or self.edit_profile.get('image_variant')=='pony':return
        self.remove_reference()
        serial = self.reference_serial
        self.reference_pending = True
        self.reference_drop.setText('Saving reference…')
        self.sync_buttons()

        def ready(result):
            if self.disposed or serial != self.reference_serial:
                return
            from PySide6.QtGui import QPixmap
            self.reference_path, data = result
            self.reference_pending = False
            self.reference_thumb.setPixmap(QPixmap.fromImage(QImage.fromData(data)).scaled(
                self.reference_thumb.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
            self.reference_thumb.show()
            self.reference_drop.setText('Change reference image')
            self.reference_drop.setToolTip(self.reference_path)
            self.sync_buttons()

        def failed(message):
            if not self.disposed and serial == self.reference_serial:
                self.reference_drop.setText('Replace or remove reference')
                self.reference_drop.setToolTip(str(message))
                self.status.setText(str(message))
        self.owner.start_disk_job(reference_preview, (path, self.project[0]), ready, failed)

    def remove_reference(self):
        self.reference_serial += 1
        self.reference_path = ''
        self.reference_pending = False
        self.reference_thumb.clear()
        self.reference_thumb.hide()
        self.reference_drop.setText('Click or drag reference image')
        self.reference_drop.setToolTip('')
        self.sync_buttons()

    def references_ready(self):
        return not self.reference_pending and (not self.h3_image or self.pictures.ready())

    def output_changed(self,width,height):
        self.resolution.sync_size(width,height)
        if self.h3_image:
            self.update_output_readout()
        else:
            self.sync_crop()
    def set_output_ratio(self):
        width,height=self.preview.source_size;c=self.preview.crop
        ratio=(max(1,round(width*c.width())),max(1,round(height*c.height())))
        if self.h3_image:
            # Mask strokes and preview changes also emit sync_crop. Do not round an
            # exact export size back through the MP slider when the aspect is intact.
            left, top, right, bottom = self.crop_pixels()
            ratio = right - left, bottom - top
            out_w, out_h = self.resolution.current_size
            if out_w * ratio[1] == out_h * ratio[0]:
                return
        self.resolution.custom_ratio=ratio
        self.resolution.aspect.blockSignals(True);self.resolution.aspect.setCurrentIndex(self.resolution.aspect.findData(None));self.resolution.aspect.blockSignals(False)
        width,height=self.resolution.canvas_size(ratio,self.resolution.slider.value())
        self.resolution.sync_size(width,height)
    def lock_changed(self,checked):
        if not self.preview.image.isNull():self.preview.checkpoint()
        self.preview.locked=checked
        if checked and self.mode=='edit' and not self.preview.image.isNull():self.set_output_ratio()
    def reset_crop(self):
        self.preview.checkpoint();self.preview.crop=QRectF(0,0,1,1)
        self.crop_preset.blockSignals(True);self.crop_preset.setCurrentIndex(0);self.crop_preset.blockSignals(False);self.update_crop_ratio_buttons()
        self.sync_crop();self.preview.update()
    def crop_pixels(self):
        width,height=self.preview.source_size;c=self.preview.crop
        left=max(0,min(width-1,round(c.left()*width)));top=max(0,min(height-1,round(c.top()*height)))
        return left,top,max(left+1,min(width,round(c.right()*width))),max(top+1,min(height,round(c.bottom()*height)))
    def sync_crop(self):
        width,height=self.preview.source_size;l,t,r,b=self.crop_pixels()
        for key,value,maximum in (('Left',l,width-1),('Top',t,height-1),('Width',r-l,width-l),('Height',b-t,height-t)):
            field=self.fields[key];field.blockSignals(True);field.setRange(0 if key in ('Left','Top') else 1,maximum);field.setValue(value);field.blockSignals(False)
        if self.mode=='edit' and self.keep_aspect.isChecked() and not self.preview.image.isNull():self.set_output_ratio()
        if self.mode=='edit':self.update_output_readout()
        if self.h3_image:
            self.status.setText(f'Source {width} × {height} · Crop {r-l} × {b-t} px · H3-Image · yellow near 1.58 MP (12 GiB guide).')
            return
        self.status.setText(f'Source {width} × {height} · Crop {r-l} × {b-t} px' + (f' · Edit output {self.resolution.current_size[0]} × {self.resolution.current_size[1]} px' if self.mode=='edit' else '') + ' · Drag crop edges or enter pixel values.')
    def numeric_crop(self,key):
        if self.preview.image.isNull():return
        width,height=self.preview.source_size;l=self.fields['Left'].value();t=self.fields['Top'].value()
        cw=self.fields['Width'].value();ch=self.fields['Height'].value()
        self.preview.checkpoint()
        if self.keep_aspect.isChecked():
            c=self.preview.crop;ratio=(c.width()*width)/max(1,c.height()*height)
            if key=='Height':cw=max(1,round(ch*ratio))
            else:ch=max(1,round(cw/ratio))
            factor=min(1,(width-l)/cw,(height-t)/ch);cw=max(1,round(cw*factor));ch=max(1,round(ch*factor))
        self.preview.crop=QRectF(l/width,t/height,min(cw,width-l)/width,min(ch,height-t)/height);self.sync_crop();self.preview.update()
    def sync_buttons(self):
        loaded=not self.preview.image.isNull() and not self.restore_failed;pending=self.review.pending_count>0
        if self.mode=='edit' and self.preview.mask_enabled and not self.preview.has_paint:loaded=False
        if getattr(getattr(self, 'lora_picker', None), 'loading', False):
            loaded = False
        self.generate.setEnabled(loaded and self.references_ready() and not self.busy and not pending and (self.mode=='upscale' or bool(self.editor.toPlainText().strip())))
        if hasattr(self, 'insert_template'):
            self.insert_template.setEnabled(not self.busy and not pending)
        self.refine.setEnabled(loaded and not self.busy and not pending and bool(self.editor.toPlainText().strip()))
    def refine_instruction(self):
        if self.busy or self.review.pending_count:return
        credentials=self.owner.ai_credentials()
        if credentials is None:return
        from .image_edit_refine import refine_instruction, PONY_REFINEMENT
        from .local_generation import load_profile
        from .effects_library import active_instructions
        from .pony_image import PREAMBLE
        profile=self.selected_image_profile()
        is_pony = profile.get('image_variant')=='pony'
        from .local_lora import active_trigger_words
        triggers=active_trigger_words(profile,'pony' if is_pony else 'image')
        if hasattr(self,'trigger_box'):
            self.trigger_box.setPlainText(', '.join(triggers))
        definitions=getattr(self.owner,'workspace_definitions',{})
        definition=definitions.get('flux_klein_i2i',{})
        template=definition.get('generation_prompts',{}).get('refine',DEFAULT_REFINEMENT)
        layout=definition.get('output_template','${edit_prompt}')
        if self.h3_image:
            template = ('Refine only the MiniMax H3-Image edit instruction. The source is <Picture 1>. '
                        'Keep every numbered <Picture n> reference, requested change and preservation constraint. '
                        'Use direct natural language. You have text only. Do not invent visual details.')
            layout = None
        elif is_pony:
            template = PONY_REFINEMENT + '\nExact preamble: ' + PREAMBLE
            layout = None
        active = active_instructions(self.owner.settings,'segment')
        if active:
            template += '\n\nUser instructions:\n' + active
        if triggers:
            template += ('\n\nEnabled LoRA trigger words:\n' + ', '.join(triggers) +
                         '\nIntegrate these trigger words naturally into the visual description. Preserve their exact spelling when they identify concepts; replace placeholder terms with the appropriate supplied subject or body part. Include each applicable trigger once within the revised prompt. Do not return a separate list or append them as an unrelated suffix.')
        before=self.editor.toPlainText();self.busy=True;self.editor.setReadOnly(True);self.serial+=1;serial=self.serial;self.sync_buttons();self.status.setText('Refining the H3-Image instruction…' if self.h3_image else 'Refining the Pony prompt…' if is_pony else 'Refining the Flux edit instruction…')
        def ready(after):
            if self.disposed or serial!=self.serial:return
            if self.editor.toPlainText()!=before:
                self.busy=False;self.editor.setReadOnly(False);self.status.setText('The prompt changed during refinement. Refine again for the current text.');self.sync_buttons();return
            self.busy=False;self.editor.setReadOnly(False);self.editor.setPlainText(after);self.review.begin(self.editor,before,after)
            self.status.setText('Review the changes and use the standard approval checkbox before Generate.');self.sync_buttons()
        def failed(message):
            if self.disposed or serial!=self.serial:return
            self.busy=False;self.editor.setReadOnly(False);self.status.setText(str(message));self.sync_buttons()
        self.owner.start_disk_job(refine_instruction,(before,template,credentials,self.owner.settings.value('api_timeout',400,int),layout,'h3_image' if self.h3_image else 'pony' if is_pony else 'flux'),ready,failed)
    def mask_tool_changed(self):self.set_tool(self.mask_mode.currentData())
    def mask_changed(self):
        self.restore_failed=False
        self.use_mask.blockSignals(True);self.use_mask.setChecked(self.preview.mask_enabled);self.use_mask.blockSignals(False)
        self.sync_buttons()
    def submit(self):
        if not self.generate.isEnabled() or self.review.pending_count:return
        crop=list(self.crop_pixels());size=self.preview.source_size
        if self.mode=='edit' and self.preview.mask_enabled and not self.preview.has_paint:
            self.status.setText('Paint an inpaint area first.');return
        if self.mode=='edit' and self.preview.native_mask is not None and self.preview.has_paint:
            from .image_mask import save_mask
            image=QImage(self.preview.native_mask);revision=self.preview.mask_revision
            self.busy=True;self.preview.setEnabled(False);self.sync_buttons();self.status.setText('Preparing the inpaint mask…')
            def ready(path):
                if self.disposed:return
                self.busy=False;self.preview.setEnabled(True)
                if crop!=list(self.crop_pixels()) or revision!=self.preview.mask_revision:
                    self.status.setText('The crop or mask changed. Generate again when ready.');self.sync_buttons();return
                self.queue_operation(crop,size,path)
            def failed(message):
                if self.disposed:return
                self.busy=False;self.preview.setEnabled(True);self.status.setText(str(message));self.sync_buttons()
            self.owner.start_disk_job(save_mask,(image,self.project[0]),ready,failed)
        else:self.queue_operation(crop,size)
    def queue_operation(self,crop,size,mask_path=''):
        try:
            network = getattr(self.owner, 'network_render', None)
            if self.mode == 'edit' and network and (network.target or {}).get('url') != self.edit_host:
                raise ValueError('Render destination changed. Reopen the editor to load its LoRAs.')
            self._queue_operation(crop,size,mask_path)
        except Exception as error:
            self.status.setText(f'Unable to queue image operation: {error}')
        finally:
            if not self.disposed:
                self.busy=False
                self.preview.setEnabled(True)
                self.sync_buttons()

    def _queue_operation(self,crop,size,mask_path=''):
        if self.project!=(self.owner.current_project_id,self.owner.project_type):self.status.setText('The project changed. Reopen this dialog for the current image.');return
        if self.catalog_entry is not None:
            from .image_upscale_ui import queue_catalog_edit
            result=queue_catalog_edit(self.owner,self.input_segment,self.catalog_entry,self.editor.toPlainText().strip(),crop=crop,source_size=size,keep_aspect=self.keep_aspect.isChecked(),mask_path=mask_path if self.preview.mask_enabled else '',painted_mask_path=mask_path,editor_state=self.editor_state(),output_size=self.resolution.current_size,steps=self.steps_slider.value(),cfg=self.cfg_slider.value()/10,references=self.reference_spec(),image_selection=self.image_selection())
            if result is not None:self.accept()
            else:self.status.setText('The image edit could not be queued. Check the source image and prompt.')
            return
        current=next((s for s in self.owner.segments if s.id==self.segment.id),None)
        if current is None or current.kind not in {'image','text'}:
            self.status.setText('The original segment is no longer available.');return
        from .image_upscale_ui import queue_upscale,queue_edit
        result=(queue_upscale(self.owner,self.segment.id,self.scale.currentData(),crop=crop,source_size=size,editor_state=self.editor_state(),input_segment=self.input_record())
                if self.mode=='upscale' else queue_edit(self.owner,self.segment.id,self.editor.toPlainText().strip(),crop=crop,source_size=size,keep_aspect=self.keep_aspect.isChecked(),mask_path=mask_path if self.preview.mask_enabled else '',painted_mask_path=mask_path,editor_state=self.editor_state(),output_size=self.resolution.current_size,steps=self.steps_slider.value(),cfg=self.cfg_slider.value()/10,references=self.reference_spec(),image_selection=self.image_selection(),input_segment=self.input_record()))
        if result is not None:self.accept()
        else:self.status.setText('The job was not queued. Check the render queue or project status.');self.sync_buttons()
    def selected_image_profile(self):
        profile=dict(self.edit_profile)
        picker=getattr(self,'lora_picker',None)
        if picker is not None:
            profile[picker.key]=picker.value()
        if hasattr(self,'edit_strength_slider'):
            profile['pony_strength']=self.edit_strength_slider.value()/100
            profile['pony_inpaint_strength']=self.mask_strength_slider.value()/100
        return profile

    def image_selection(self):
        from .local_generation import image_edit_selection
        return image_edit_selection(self.selected_image_profile())

    def update_trigger_box(self):
        if not hasattr(self,'trigger_box'):return
        from .local_lora import active_trigger_words
        profile=self.selected_image_profile()
        self.trigger_box.setPlainText(', '.join(active_trigger_words(profile,'pony' if profile.get('image_variant')=='pony' else 'image')))

    def input_record(self):
        return {**self.input_segment.to_dict(),'_archive_source':list(getattr(self.input_segment,'_archive_source',()) or ())}
    def editor_state(self):
        state=dict(tool=self.preview.tool,keep_aspect=self.keep_aspect.isChecked(),crop_preset=self.crop_preset.currentText(),
                   zoom=self.preview.zoom_factor,pan=[self.preview.pan.x(),self.preview.pan.y()],sidebar_scroll=self.sidebar.verticalScrollBar().value())
        if self.mode=='edit':state.update(brush_size=self.mask_size.value(),hardness=self.mask_hardness.value(),use_mask=self.preview.mask_enabled)
        return state
    def restore_editor(self):
        spec=self.saved_editor_spec
        if not spec:return
        from PySide6.QtCore import QPointF
        state=spec.get('editor_state') or {};width,height=self.preview.source_size
        crop=spec.get('crop')
        if crop and len(crop)==4:
            l,t,r,b=crop
            if not (0<=l<r<=width and 0<=t<b<=height):
                self.restore_failed=True;self.status.setText('The saved crop does not match the original input image.');return
            self.preview.crop=QRectF(l/width,t/height,(r-l)/width,(b-t)/height)
        locked=state.get('keep_aspect',spec.get('keep_aspect',True));self.preview.locked=bool(locked)
        self.keep_aspect.blockSignals(True);self.keep_aspect.setChecked(bool(locked));self.keep_aspect.blockSignals(False)
        self.crop_preset.blockSignals(True);self.crop_preset.setCurrentText(state.get('crop_preset','Original'));self.crop_preset.blockSignals(False);self.update_crop_ratio_buttons()
        if self.mode=='edit':
            self.editor.setPlainText(spec.get('instruction',''))
            if spec.get('steps'):self.steps_slider.setValue(int(spec['steps']))
            if spec.get('cfg') is not None:self.cfg_slider.setValue(round(float(spec['cfg'])*10))
            self.mask_size.setValue(int(state.get('brush_size',64)));self.mask_hardness.setValue(int(state.get('hardness',75)))
            self.set_tool(state.get('tool','brush' if spec.get('mask_path') else 'crop'))
            refs=spec.get('references') or []
            if self.h3_image:
                for ref in refs:
                    self.pictures.add(ref['path'], ref.get('type'), ref.get('weight', .7))
            elif refs and refs[0].get('path'):
                ref=refs[0];self.load_reference(ref['path']);self.reference_type.setCurrentText(ref.get('type','Style Reference'));self.reference_weight.setValue(float(ref.get('weight',.7)))
        self.sync_crop()
        if self.mode=='edit' and spec.get('output_size'):
            self.resolution.sync_size(*spec['output_size']);self.update_output_readout()
        zoom=state.get('zoom')
        if zoom:self.preview.set_zoom(float(zoom))
        pan=state.get('pan') or [0,0];self.preview.pan=QPointF(*pan);self.preview.update()
        QTimer.singleShot(0,lambda:self.sidebar.verticalScrollBar().setValue(int(state.get('sidebar_scroll',0))) if not self.disposed else None)
        mask_path=spec.get('painted_mask_path') or spec.get('mask_path')
        if self.mode=='edit' and mask_path:
            self.busy=True;self.preview.setEnabled(False);self.sync_buttons();self.status.setText('Loading saved inpaint mask…')
            def ready(result):
                if self.disposed:return
                mask,painted=result;self.preview.native_mask=mask;self.preview.has_paint=painted
                self.preview.mask_enabled=bool(state.get('use_mask',bool(spec.get('mask_path'))));self.preview.mask_revision+=1
                self.preview.rebuild_overlay();self.preview._undo.clear();self.preview._redo.clear()
                self.busy=False;self.preview.setEnabled(True);self.mask_changed();self.preview.historyChanged.emit();self.preview.update();self.sync_crop()
                if spec.get('output_size'):self.resolution.sync_size(*spec['output_size']);self.update_output_readout()
            def failed(message):
                if self.disposed:return
                self.busy=False;self.preview.setEnabled(True);self.restore_failed=True;self.status.setText(str(message));self.sync_buttons()
            self.owner.start_disk_job(load_saved_mask,(mask_path,self.preview.source_size),ready,failed)
    def reference_spec(self):
        if not self.references_ready():
            raise ValueError('Wait for references to finish saving or remove failed imports.')
        if self.h3_image:
            return self.pictures.value()
        if self.edit_profile.get('image_variant')=='pony':return []
        if not self.reference_path or self.reference_weight.value()<=0:return []
        return [dict(path=self.reference_path,type=self.reference_type.currentText(),weight=self.reference_weight.value())]
    def done(self,result):
        self.disposed=True;self.serial+=1;self.review.finish(plain=True);super().done(result)

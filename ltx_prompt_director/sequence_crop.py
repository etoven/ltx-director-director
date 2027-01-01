"""Non-destructive framing for the sequence track and individual strips."""
from copy import deepcopy
from threading import Event
from zipfile import BadZipFile

import av
import numpy as np
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QToolButton

from .image_editor_design import icon
from .local_sequence_crop import box_for, valid_crop
from .project_archive import materialize_source
from .segment_crop import CropDialog, FramingPreview, initial_rect, pixel_box


def black_edges(images):
    # Use the brightest sample at each pixel so a fade cannot create a matte.
    light = np.maximum.reduce([np.asarray(image.convert('L')) for image in images])
    def margins(lines):
        count = len(lines)
        dark = (lines <= 24).mean(axis=1) >= .975
        def inset(edge):
            depth = int(edge.argmin())
            if not 2 <= depth < count * .43:
                return 0
            # Step just inside the antialiased fringe of the picture.
            return depth + max(2, round(count*.0015))
        return inset(dark), count-inset(dark[::-1])
    left, right = margins(light.T)
    top, bottom = margins(light)
    return left, top, right, bottom


def load_movie(shot, offset):
    from PIL import Image
    path = str(materialize_source(shot))
    count = max(1, round(shot.duration*24))
    samples = []
    with av.open(path) as movie:
        stream = movie.streams.video[0]
        origin = next(movie.decode(stream)).time or 0
        for frame in dict.fromkeys((offset, count//4, count//2, count*3//4)):
            target = origin + (int(shot.trim_start or 0)+frame)/24
            movie.seek(int(target/stream.time_base), stream=stream, backward=True)
            image = None
            for decoded in movie.decode(stream):
                if image is not None and (decoded.time or 0) > target + float(stream.time_base)/2 + 1e-7:
                    break
                image = decoded
            if image is not None:
                samples.append(image.to_image())
    if not samples:
        raise ValueError('No video frames available for cropping.')
    preview = samples[0]
    size = preview.size
    edges = black_edges([s for s in samples if s.size == size])
    preview.thumbnail((2048,1536), Image.Resampling.LANCZOS)
    pixels = preview.convert('RGBA').tobytes()
    return path, size, QImage(pixels, *preview.size, QImage.Format.Format_RGBA8888).copy(), edges


def canvas_frame(target):
    from PySide6.QtGui import QColor, QPainter, QPen
    w,h = target
    scale = min(1, 1600/w, 1000/h)
    image = QImage(round(w*scale), round(h*scale), QImage.Format.Format_RGB32)
    image.fill(QColor('#283440'))
    painter = QPainter(image)
    painter.setPen(QPen(QColor('#3a4959')))
    for i in range(1, 16):
        x,y = round(i*image.width()/16), round(i*image.height()/16)
        painter.drawLine(x,0,x,image.height())
        painter.drawLine(0,y,image.width(),y)
    painter.end()
    return '', target, image, (0,0,w,h)


def has_picture(rgb):
    # Ignore compression noise and isolated bright specks in black leaders.
    luma = rgb @ np.array([.2126, .7152, .0722], dtype=np.float32)
    return np.count_nonzero(luma > 16) >= max(1, luma.size // 200)


def track_frame(shots, crops, sample, target, cancel):
    """Scan visible source frames on the sequence clock, independent of the playhead."""
    from .shot_sequence import FPS, _frames
    from contextlib import closing
    for shot in shots:
        if cancel.is_set():
            return None
        if not shot.media_path:
            continue
        local = valid_crop(crops.get(shot.id))
        try:
            clip = dict(path=str(materialize_source(shot)), trim_start=int(shot.trim_start or 0),
                        frames=max(1,round(shot.duration*FPS)))
            with closing(_frames(clip,160,90,cancel,seek=True,fill_sample=True)) as frames:
                for offset, pixels in enumerate(frames):
                    if local:
                        x,y,r,b,w,h = local
                        pixels = pixels[int(y*90/h):max(int(y*90/h)+1,round(b*90/h)),
                                        int(x*160/w):max(int(x*160/w)+1,round(r*160/w))]
                    if has_picture(pixels):
                        break
                else:
                    continue
            path, size, image, edges = load_movie(shot,offset)
        except (OSError, ValueError, KeyError, StopIteration, BadZipFile, av.FFmpegError):
            continue
        if not local:
            return path, size, image, edges
        x,y,r,b = box_for(local,*size)
        l,t,right,bottom = box_for(local,image.width(),image.height())
        image = image.copy(l,t,right-l,bottom-t)
        w,h = r-x,b-y
        left,top,right,bottom = edges
        return path,(w,h),image,(min(w,max(0,left-x)),min(h,max(0,top-y)),
                                 max(0,min(w,right-x)),max(0,min(h,bottom-y)))
    if sample:
        from .local_latent_player import read_latent_preview_image
        image = read_latent_preview_image(*sample)
        if not image.isNull():
            small = image.scaled(160,90).convertToFormat(QImage.Format.Format_RGB888)
            if has_picture(np.frombuffer(small.constBits(),np.uint8).reshape(90,160,3)):
                return '',target,image,(0,0,*target)
    return canvas_frame(target)


class MoviePreview(FramingPreview):
    bars = None

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if not self.drag or not self.bars:
            return
        rect = self.image_rect()
        c = self.crop
        edges = self.drag[-1]
        self.guides = self.guides if edges == 'move' else (None, None)
        # Keep the opposite corner anchored on resize, as in the still editor.
        choices = []
        for i, (edge, current, target, scale) in enumerate(zip(
                'ltrb', c.getCoords(), self.bars, (rect.width(), rect.height())*2)):
            if target in (0, 1) or (edges != 'move' and edge not in edges):
                continue
            distance = abs(target-current)*scale
            if distance > 8:
                continue
            if edges == 'move':
                pos = target - (c.width() if i==2 else c.height() if i==3 else 0)
                if 0 <= pos <= 1-(c.height() if i%2 else c.width())+1e-9:
                    (c.moveTop if i%2 else c.moveLeft)(pos)
                    self.guides = (self.guides[0],target) if i%2 else (target,self.guides[1])
            else:
                factor = 1 + (target-current)*(1 if i>=2 else -1)/(c.height() if i%2 else c.width())
                w,h = c.width()*factor,c.height()*factor
                x = c.right()-w if 'l' in edges else c.left()
                y = c.bottom()-h if 't' in edges else c.top()
                if min(w,h) > .001 and x>=0 and y>=0 and x+w<=1 and y+h<=1:
                    choices.append((distance, i, QRectF(x,y,w,h), target))
        if choices:
            _, i, self.crop, target = min(choices, key=lambda item:item[0])
            self.guides = (None,target) if i%2 else (target,None)
        self.update()


class MovieCrop(CropDialog):
    preview_class = MoviePreview

    def __init__(self, panel, shot, track, offset, sample=None):
        self.sample = sample
        self.panel, self.track, self.offset = panel, track, offset
        owner = panel.owner
        self.revision = owner.workspace_revision
        self.initial = self.state(owner, shot)
        super().__init__(owner, shot, title='Crop Sequence' if track else 'Crop Video',
                         subtitle='All groups and segments' if track else shot.name, separate_status=True)
        self.remove = self.footer_button('Clear track crop' if track else 'Clear strip crop',
                                          lambda: self.save(None), left=True, role='danger')
        self.remove.setEnabled(bool(owner.shot_sequence_settings.get('track_crop')) if track else
                               shot.id in owner.shot_sequence_settings.get('strip_crops', {}))
        self.bars = self.footer_button('Fit inside black bars', self.fit_bars, left=True)
        self.bars.setEnabled(False)

    def state(self, owner, shot):
        opts = owner.shot_sequence_settings
        if self.track:
            return owner.workspace_engine, opts.get('track_crop'), opts.get('strip_crops')
        return (owner.workspace_engine, shot.id, shot.trim_start, shot.duration,
                getattr(shot, '_media_digest', None), opts.get('track_crop'),
                opts.get('strip_crops', {}).get(shot.id))

    def load_source(self):
        if self.track:
            shots = deepcopy(self.panel.sequence_shots)
            crops = deepcopy(self.owner.shot_sequence_settings.get('strip_crops',{}))
            cancel = Event()
            self.finished.connect(lambda _: cancel.set())
            self.status.setText('Finding first non-black frame…')
            self.owner.start_disk_job(track_frame, (shots,crops,self.sample,self.target,cancel),
                                      self.loaded, self.use_canvas)
            return
        self.owner.start_disk_job(load_movie, (deepcopy(self.segment),self.offset), self.loaded, self.failed)

    def use_canvas(self, error):
        if not self.closed:
            self.loaded(canvas_frame(self.target))

    def target_size(self):
        output = self.owner.project_output()
        return output['width'], output['height']

    def loaded(self, data):
        if self.closed:
            return
        path, size, image, box = data
        opts = self.owner.shot_sequence_settings
        saved = valid_crop(opts.get('track_crop') if self.track else opts.get('strip_crops',{}).get(self.segment.id))
        super().loaded((path,size,image))
        self.preview.crop = initial_rect(size, self.target, list(box_for(saved,*size)) if saved else None)
        if self.track:
            self.status.setText('All groups and segments · after strip crops' if opts.get('strip_crops')
                                else f'All groups and segments · {self.target[0]} × {self.target[1]}')
        w,h = size
        if box != (0,0,w,h) and box[0] < box[2] and box[1] < box[3]:
            self.preview.bars = tuple(v/n for v,n in zip(box,(w,h,w,h)))
            self.bars.setEnabled(True)
        self.preview.update()

    def fit_bars(self):
        self.preview.checkpoint()
        l,t,r,b = self.preview.bars
        w,h = self.preview.source_size
        ratio = self.target[0]*h/(self.target[1]*w)
        width = min(r-l,(b-t)*ratio)
        height = width/ratio
        self.preview.crop = QRectF((l+r-width)/2,(t+b-height)/2,width,height)
        self.preview.update()

    def commit(self):
        size = self.preview.source_size
        self.save([*pixel_box(self.preview.crop,size), *size])

    def save(self, value):
        owner, shot = self.owner, self.segment
        current = shot if self.track else next((s for s in self.panel.sequence_shots if s.id == shot.id), None)
        if (self.project != owner.current_project_id or self.revision != owner.workspace_revision
                or self.target_size() != self.target or not current or current.media_path != self.source
                or self.initial != self.state(owner,current) or (not self.track and owner.linked_group(current.render_group))):
            self.failed('Timeline changed. Reopen Crop video.')
            return
        opts = dict(owner.shot_sequence_settings)
        if self.track:
            if value:
                opts['track_crop'] = value
            else:
                opts.pop('track_crop',None)
        else:
            crops = dict(opts.get('strip_crops',{}))
            if value:
                crops[shot.id] = value
            else:
                crops.pop(shot.id,None)
            opts['strip_crops'] = crops
        owner.shot_sequence_settings = opts
        if owner.workspace_engine != 'shot_sequence':
            owner.grouped_sequence.refresh()
        self.panel.refresh()
        owner.mark_dirty()
        if owner.workspace_engine != 'shot_sequence' and self.panel.sequence_shots and not self.panel.owns_preview:
            owner.grouped_sequence.activate_timeline(owner.audio_panel.transport.position/1000)
        self.accept()


def open_crop(owner, ident=None):
    panel = owner.shot_sequence_panel
    panel.pause_for_edit()
    if ident is None and owner.workspace_engine != 'shot_sequence':
        owner.grouped_sequence.refresh()
    shots = panel.sequence_shots
    if ident is None:
        from .models import Segment
        canvas = Segment('Sequence', '', '', 'text', 'text', '', 1)
        sample = panel.nearest_pending_latent(0) if shots and not shots[0].media_path else None
        MovieCrop(panel,canvas,True,0,sample).open()
        return
    for shot,clip in zip(shots,panel.shots.clips):
        if shot.id != ident or not shot.media_path:
            continue
        frame = round((panel.shots.playhead-clip['start'])*24)
        if not 0 <= frame < round(shot.duration*24):
            frame = int(shot.duration*12)
        MovieCrop(panel,shot,False,frame).open()
        return


def track_button(owner, parent):
    button = QToolButton(parent)
    button.setIcon(icon(1))
    button.setToolTip('Crop the entire sequence · all groups and segments')
    button.setAccessibleName('Crop sequence track')
    button.setAutoRaise(True)
    button.setStyleSheet('QToolButton {padding:2px; border:1px solid #435764; border-radius:4px; background:#22323d} QToolButton:hover {background:#354e60} QToolButton:checked {border-color:#62cee5}')
    button.setCheckable(True)
    def edit_track():
        button.setChecked(bool(owner.shot_sequence_settings.get('track_crop')))
        open_crop(owner)
    button.clicked.connect(edit_track)
    return button

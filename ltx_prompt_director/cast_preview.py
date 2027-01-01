"""Cast attached media or a live view of video/Flux inference to another room."""
from .menu_strings import MENU_TEXT
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from importlib.resources import files
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
import contextlib
import mimetypes
import os
import secrets
import socket
import threading
import time
from urllib.parse import urlsplit
from PySide6.QtCore import QObject,Signal,QTimer,Qt,QUrl,QEvent
from PySide6.QtGui import QImage,QColor,QIcon,QDesktopServices,QPixmap
from PySide6.QtMultimedia import QMediaPlayer,QVideoSink
from PySide6.QtWidgets import QMenu,QLabel


def phone_qr_png(url):
    """Local QR with a full quiet zone; no third-party URL service."""
    import qrcode
    image=qrcode.make(url,box_size=6,border=4)
    output=BytesIO();image.save(output,format='PNG');return output.getvalue()


class PhonePreviewQR(QLabel):
    def __init__(self,parent,url,png):
        super().__init__(parent)
        self.url=url
        self.setAccessibleName('Scan to open live preview on your phone')
        self.setToolTip('Scan to open live preview on your phone\n'+url)
        self.setStyleSheet('background:white;border:0;')
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.image=QPixmap();self.image.loadFromData(png)
        parent.installEventFilter(self);self.place()

    def place(self):
        parent=self.parentWidget()
        # Nearest-neighbor scaling keeps QR edges crisp.
        size=min(180,max(100,parent.width()//5),max(1,parent.height()-40))
        self.setPixmap(self.image.scaled(size,size,Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.FastTransformation))
        self.resize(size,size);self.move(max(0,parent.width()-size-24),min(64,max(0,parent.height()-size-16)))
        self.raise_();self.show()

    def eventFilter(self,watched,event):
        if event.type() in (QEvent.Type.Resize,QEvent.Type.Show):self.place()
        return False


class PreviewMediaServer:
    def __init__(self):
        self.token=secrets.token_urlsafe(24);self.media=None
        self.movies={}
        self.changed=threading.Condition();self.latest=None;self.sequence=0
        self.presented_frames=0;self.last_presented=None
        self.closed=threading.Event();self.connections=set()
        from websockets.sync.server import serve
        self.websocket=serve(self._frames,'0.0.0.0',0,max_size=2048,close_timeout=1)
        threading.Thread(target=self.websocket.serve_forever,daemon=True).start()
        server=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_HEAD(self):self.serve(False)
            def do_GET(self):self.serve(True)
            def serve(self,body):
                parts=urlsplit(self.path).path.split('/')
                if len(parts)!=3 or not secrets.compare_digest(parts[1],server.token):self.send_error(404);return
                name=parts[2]
                if name in ('cast-metrics.png', 'render-metrics.png', 'render-stages.png'):
                    data = files('ltx_prompt_director').joinpath('assets', name).read_bytes()
                    self.send_response(200)
                    self.send_header('Content-Type', 'image/png')
                    self.send_header('Content-Length', str(len(data)))
                    self.end_headers()
                    if body:self.wfile.write(data)
                    return
                if name=='phone-qr.png':
                    host=self.headers.get('Host','localhost:'+str(server.http.server_port))
                    url=f'http://{host}/{server.token}/canvas'
                    data=phone_qr_png(url)
                    self.send_response(200);self.send_header('Content-Type','image/png')
                    self.send_header('Content-Length',str(len(data)));self.end_headers()
                    if body:self.wfile.write(data)
                    return
                if name=='canvas':
                    page=files('ltx_prompt_director').joinpath('assets/cast-preview.html').read_text(encoding='utf-8')
                    page=page.replace('__WS_PORT__',str(server.websocket.socket.getsockname()[1]))
                    data=page.encode('utf-8');self.send_response(200)
                    self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Cache-Control','no-store')
                    self.send_header('Content-Length',str(len(data)));self.end_headers()
                    if body:self.wfile.write(data)
                    return
                with server.changed:
                    path=server.media if name=='media' else server.movies.get(name)
                if path is None:self.send_error(404);return
                try:
                    with (BytesIO(path) if isinstance(path, bytes) else Path(path).open('rb')) as stream:
                        size=len(path) if isinstance(path, bytes) else os.fstat(stream.fileno()).st_size
                        start=0;end=max(0,size-1)
                        requested=self.headers.get('Range','')
                        if requested.startswith('bytes='):
                            try:
                                first,last=requested[6:].split('-',1)
                                if first:start=int(first);end=min(end,int(last)) if last else end
                                else:start=max(0,size-int(last))
                                if start<0 or start>=size or end<start:raise ValueError()
                            except ValueError:self.send_error(416);return
                        self.send_response(206 if requested else 200)
                        self.send_header('Content-Type','video/webm' if isinstance(path, bytes) else mimetypes.guess_type(str(path))[0] or 'application/octet-stream')
                        self.send_header('Access-Control-Allow-Origin','*');self.send_header('Accept-Ranges','bytes')
                        self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(end-start+1 if size else 0))
                        if requested:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
                        self.end_headers()
                        if body:
                            stream.seek(start);left=end-start+1
                            while left>0:
                                data=stream.read(min(256*1024,left))
                                if not data:break
                                self.wfile.write(data);left-=len(data)
                except (OSError,ConnectionError):pass
        self.http=ThreadingHTTPServer(('0.0.0.0',0),Handler);self.http.daemon_threads=True
        threading.Thread(target=self.http.serve_forever,daemon=True).start()

    def url(self,host,name):return f'http://{host}:{self.http.server_port}/{self.token}/{name}'

    def push(self,header,pixels):
        # One owned frame, never an accumulating stream/encoding queue.
        with self.changed:
            header = dict(header)
            movie = header.pop('_movie', None)
            if movie:
                # Never expose the local path. Allow an in-flight download across a step change.
                name = next((k for k, v in self.movies.items() if v == movie), None)
                if not name:
                    name = secrets.token_urlsafe(16) + '.mp4'
                    self.movies[name] = movie
                    if len(self.movies) > 2:
                        del self.movies[next(iter(self.movies))]
                header['movie'] = name
            else:
                self.movies.clear()
            self.sequence+=1;self.latest=(dict(header,sequence=self.sequence),pixels)
            self.changed.notify_all()

    def _frames(self,connection):
        if connection.request.path!=f'/{self.token}/frames':connection.close(1008,'Unknown preview session');return
        with self.changed:self.connections.add(connection)
        seen=0
        sent_badge = None
        try:
            while not self.closed.is_set():
                with self.changed:
                    self.changed.wait_for(lambda:self.closed.is_set() or self.sequence>seen,timeout=.5)
                    if self.closed.is_set():break
                    if self.sequence==seen:continue
                    header,pixels=self.latest;seen=header['sequence']
                packet = header
                if header.get('status'):
                    status = dict(header['status'])
                    badge = status.pop('group_badge', '')
                    if badge != sent_badge:
                        status['group_badge'] = badge
                        sent_badge = badge
                    packet = dict(header, status=status)
                connection.send(json.dumps(packet));connection.send(pixels)
                # One in-flight frame per receiver. A slow TV skips stale frames.
                acknowledgement=json.loads(connection.recv(timeout=10))
                if acknowledgement.get('presented')!=seen:break
                with self.changed:
                    self.presented_frames+=1;self.last_presented=header
        except Exception:pass  # Receiver disconnection must never stop generation.
        finally:
            with self.changed:self.connections.discard(connection)

    def close(self):
        if self.closed.is_set():return
        self.closed.set()
        with self.changed:
            connections=tuple(self.connections);self.changed.notify_all()
        for connection in connections:
            with contextlib.suppress(Exception):connection.close()
        self.websocket.shutdown();self.http.shutdown();self.http.server_close()


def cast_members(job, jobs):
    live = [entry for entry in jobs if entry.state in {'Waiting', 'Rendering', 'Cancelling'}]
    runs = {entry.queue_run_id for entry in live if entry.queue_run_id}
    batches = {entry.group_id for entry in live if entry.group_id}
    completed = [entry for entry in jobs if entry.state == 'Complete'
                 and (entry.queue_run_id in runs or entry.group_id in batches)]
    return completed + [job] + [entry for entry in live if entry is not job]


def cast_elapsed(members, now):
    # Concurrent intervals contribute wall time only once.
    intervals = []
    historical = 0
    for entry in members:
        if entry.started_at is None:
            historical += entry.elapsed_seconds or 0
        elif entry.state in {'Rendering', 'Cancelling', 'Complete'}:
            end = entry.started_at + (entry.elapsed_seconds or 0) if entry.state == 'Complete' else now
            intervals.append((entry.started_at, end))
    last = 0
    for start, end in sorted(intervals):
        historical += max(0, end - max(start, last))
        last = max(last, end)
    return historical


def cast_job_status(job, jobs):
    now = time.monotonic()
    members = cast_members(job, jobs)
    from .render_queue import estimated_remaining
    remaining = job.eta_seconds if job.eta_seconds is not None else job.expected_seconds
    outstanding = [entry for entry in jobs if entry.state in {'Waiting', 'Rendering', 'Cancelling'}]
    remaining_total = estimated_remaining(outstanding, now)
    total = None if remaining_total is None else cast_elapsed(members, now) + remaining_total
    from .render_stages import display_stage, ROWS
    stage, label = display_stage(job)
    return dict(stage_row=ROWS.index(stage), stage_label=label, name=job.title, group=job.display_group, group_badge=job.group_badge,
                mode=job.mode if job.mode in ('fl2va','ref2va') else '', model=job.model, kind=job.kind, sequence=f'{members.index(job)+1}/{len(members)}',
                step=f'{job.sampling_step}/{job.sampling_steps}' if job.sampling_steps else str(job.sampling_step or '—'),
                layer=job.network_layer,
                percent=f'{job.percent:.0f}%' if job.percent is not None else job.state,
                remaining=None if remaining is None else round(remaining),
                total=None if total is None else round(total))


class CastPreviewController(QObject):
    phone_server_ready=Signal(object)
    device_found=Signal(object)
    status=Signal(str)
    server_ready=Signal(int,object)
    connection_done=Signal(int,str)
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.devices={};self.browser=None;self.device=None;self.server=None
        self.source='video';self.signature=None;self.busy=False;self.generation=0;self.closed=threading.Event()
        self.snapshot=None;self.snapshot_key=None;self.retry_after=0
        preview = owner.render_preview_panel
        self.button = preview.embedded_cast
        self.button.setObjectName('castPreview')
        self.fullscreen_button = preview.fullscreen_window.cast
        self.fullscreen_button.show()
        preview.controls_overlay.set_available(top=True)
        preview.fullscreen_window.controls_overlay.set_available(top=True)
        self.cast_icon = self.button.icon()
        self.connected_icon = QIcon(str(files('ltx_prompt_director').joinpath('assets/toolbar-cast-connected.svg')))
        self.update_cast_button()
        preview.cast_controller = self
        self.followed_job = None
        self.preview_key = None
        self.preview_image = QImage()
        self.preview_player = QMediaPlayer(self)
        self.preview_sink = QVideoSink(self)
        self.preview_player.setVideoSink(self.preview_sink)
        self.preview_player.setLoops(QMediaPlayer.Loops.Infinite)
        self.preview_sink.videoFrameChanged.connect(self._movie_frame)
        self.restore_mute = None
        self.media_url = None
        self.browser_view = False
        self.pending_browser = False
        self.commands = ThreadPoolExecutor(max_workers=1, thread_name_prefix='director-cast')
        self.button.clicked.connect(lambda: self.menu(self.button))
        self.fullscreen_button.clicked.connect(lambda: self.menu(self.fullscreen_button))
        self.device_found.connect(self.found)
        self.status.connect(lambda message:owner.statusBar().showMessage(message,8000))
        self.timer=QTimer(self);self.timer.setInterval(1000//24);self.timer.timeout.connect(self.update)
        self.server_ready.connect(self._accept_server);self.connection_done.connect(self._connection_done)
        self.phone_codes=[]
        self.phone_server_ready.connect(self._phone_server_ready)
        QTimer.singleShot(0,self.enable_phone_preview)
        self.discover()

    def enable_phone_preview(self):
        if self.closed.is_set():return
        if self.server is not None:
            self._phone_server_ready(self.server);return
        def create():
            try:
                server=PreviewMediaServer()
                if self.closed.is_set():server.close();return
                self.phone_server_ready.emit(server)
            except OSError as error:self.status.emit('Phone preview unavailable: '+str(error))
        self.commands.submit(create)

    def _phone_server_ready(self,server):
        if self.closed.is_set():server.close();return
        if self.server is not None and self.server is not server:server.close()
        else:self.server=server
        self.browser_view=True;self.timer.start()
        from PySide6.QtNetwork import QNetworkInterface,QAbstractSocket
        if self.device is not None:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as route:
                route.connect((self.device.cast_info.host,8009));host=route.getsockname()[0]
        else:
            host=next((ip.toString() for ip in QNetworkInterface.allAddresses()
                if ip.protocol()==QAbstractSocket.NetworkLayerProtocol.IPv4Protocol
                and not ip.isLoopback() and not ip.isLinkLocal()),'127.0.0.1')
        url=self.server.url(host,'canvas');png=phone_qr_png(url)
        for code in self.phone_codes:code.deleteLater()
        panel=self.owner.render_preview_panel
        self.phone_codes=[PhonePreviewQR(parent,url,png) for parent in
                          (panel.video_surface,panel.fullscreen_window)]
        self.update()

    def discover(self):
        if self.browser is not None:return
        def run():
            try:
                import pychromecast
                browser=pychromecast.get_chromecasts(blocking=False,callback=lambda cast:self.device_found.emit(cast))
                if self.closed.is_set():browser.stop_discovery()
                else:self.browser=browser
            except Exception as error:self.status.emit('Chromecast discovery unavailable: '+str(error)[:160])
        threading.Thread(target=run,daemon=True).start()

    def found(self,cast):
        if self.closed.is_set():return
        self.devices[str(cast.uuid)]=cast
        self.update_cast_button()

    def update_cast_button(self):
        if self.device:
            label = 'Casting to ' + self.device.name
            icon, tooltip = self.connected_icon, label
        else:
            label, icon = 'Cast', self.cast_icon
            tooltip = f'Cast video or Flux previews · {len(self.devices)} device(s) available'
        for button in (self.button, self.fullscreen_button):
            button.setIcon(icon)
            button.setToolTip(tooltip)
            button.setAccessibleName(label)

    def menu(self, anchor):
        menu=QMenu(anchor)
        if not self.devices:menu.addAction(MENU_TEXT['castpreviewcontroller_searching_for_chromecast_devices']).setEnabled(False)
        for key,device in sorted(self.devices.items(),key=lambda pair:pair[1].name):
            target=menu.addMenu(device.name)
            target.addAction(MENU_TEXT['castpreviewcontroller_watch_video_preview'],lambda checked=False,k=key:self.start(k,'video'))
            target.addAction(MENU_TEXT['castpreviewcontroller_watch_flux_image_preview'],lambda checked=False,k=key:self.start(k,'image'))
        if self.device:menu.addAction(MENU_TEXT['castpreviewcontroller_stop_casting'],self.stop)
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def open_in_browser(self):
        if self.closed.is_set():
            return
        if self.server is None and self.busy:
            self.pending_browser = True
            return
        try:
            if self.server is None:
                self.server = PreviewMediaServer()
                self.snapshot_key = None
            self.browser_view = True
            self.timer.start()
            self.update()
            if self.device is not None:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
                    route.connect((self.device.cast_info.host, 8009))
                    host = route.getsockname()[0]
            else:
                from PySide6.QtNetwork import QNetworkInterface, QAbstractSocket
                host = next((ip.toString() for ip in QNetworkInterface.allAddresses()
                             if ip.protocol() == QAbstractSocket.NetworkLayerProtocol.IPv4Protocol
                             and not ip.isLoopback() and not ip.isLinkLocal()), '127.0.0.1')
            url = self.media_url or self.server.url(host, 'canvas')
            if not QDesktopServices.openUrl(QUrl(url)):
                self.status.emit('Open this preview URL in your browser: ' + url)
        except OSError as error:
            self.status.emit('Could not open the browser preview: ' + str(error))

    def start(self,key,source='video'):
        continuous = self.device is self.devices[key] and self.signature == ('live',)
        if not continuous:
            self.generation += 1
            self.signature = None
            self.busy = False
            self.media_url = None
        self.device = self.devices[key]
        self.source = source
        self.followed_job = None
        self._clear_job_preview()
        self.snapshot_key=None;self.retry_after=0
        self.update_cast_button()
        self.timer.start()
        self.update()

    def command(self, name, value=None):
        if self.device is None or not self.media_url or self.busy:
            return False
        controller = self.device.media_controller
        session = self.generation
        def send():
            if session != self.generation:
                return
            try:
                if name == 'toggle':
                    controller.pause() if controller.status.player_state == 'PLAYING' else controller.play()
                elif name == 'seek':
                    paused = controller.status.player_state != 'PLAYING'
                    controller.seek(value)
                    if paused:
                        controller.pause()
                elif name == 'stop':
                    controller.seek(0)
                    controller.pause()
            except Exception as error:
                self.status.emit('Chromecast transport: ' + str(error)[:160])
        self.commands.submit(send)
        return True

    def sync_receiver(self, panel):
        status = getattr(self.device.media_controller, "status", None)
        if not self.media_url or status is None or status.content_id != self.media_url:
            return
        duration = round(max(0, getattr(status, 'duration', 0) or 0) * 1000)
        if duration and not getattr(self.owner, '_editing_preview', False) and panel.duration != duration:
            panel.duration_changed(duration)
        position = round(max(0, status.adjusted_current_time) * 1000)
        playing = status.player_state == 'PLAYING'
        panel.position_changed(position)
        panel.playback_changed(QMediaPlayer.PlaybackState.PlayingState if playing else QMediaPlayer.PlaybackState.PausedState)
        self.owner.sync_cast_playhead(position)

    def mute_local(self, mute):
        panel = self.owner.render_preview_panel
        audio = self.owner.audio_panel.transport
        if mute and self.restore_mute is None:
            audio.suppressed = True
            panel.player.pause()
            audio.pause()
            self.restore_mute = panel.audio.isMuted()
            panel.audio.setMuted(True)
        elif not mute and self.restore_mute is not None:
            panel.audio.setMuted(self.restore_mute)
            self.restore_mute = None
            audio.suppressed = False

    def _clear_job_preview(self):
        self.preview_key = None
        self.preview_player.stop()
        self.preview_player.setSource(QUrl())
        self.preview_image = QImage()

    def _movie_frame(self, frame):
        if frame.isValid() and self.preview_key and self.preview_key[0] == 'video':
            from .video_runtime import video_frame_image
            image=video_frame_image(frame)
            if not image.isNull():self.preview_image=image

    def _job_frame(self, job):
        from .local_latent_player import nearest_latent_index, read_latent_preview_image
        event = job.preview_event or {}
        media, path = event.get('media'), event.get('path')
        if not path or media not in {'video', 'latent_frames', 'image'}:
            return self.preview_image
        index = 0
        if media == 'latent_frames':
            frame = int((time.monotonic() - (job.started_at or 0)) * event['fps']) % max(1, event['frames'])
            index = nearest_latent_index(max(1, event['latent_frames']), frame)
        key = (media, path, id(event), index)
        if key != self.preview_key:
            if media == 'video':
                self.preview_key = key
                self.preview_player.setSource(QUrl.fromLocalFile(path))
                self.preview_player.play()
            else:
                try:
                    image = read_latent_preview_image(event, index)
                except (OSError, ValueError):
                    return self.preview_image
                self.preview_key = key
                if not image.isNull():
                    self.preview_image = image
        return self.preview_image

    def update(self):
        if self.closed.is_set() or (self.device is None and not self.browser_view):return
        if self.device is None and self.snapshot is not None and self.server is not None and not self.server.connections:return
        panel=self.owner.render_preview_panel
        image=panel.current_frame
        jobs = self.owner.render_queue.jobs
        active = next((job for job in jobs if job.state in {'Rendering', 'Cancelling'}), None)
        if active is None:
            active = next((job for job in jobs if job.state == 'Waiting'), None)
        if active and self.followed_job != active.id:
            if self.followed_job is not None:
                self.source = 'image' if active.kind == 'Image' else 'video'
            self.followed_job = active.id
            self._clear_job_preview()
        following = active is not None and (self.source == 'video' or active.kind == 'Image')
        event = (active.preview_event or {}) if following else {}
        movie = event.get('path') if event.get('preview_mode') == 'tiny' and event.get('media') == 'video' else None
        if movie:
            if self.preview_key:
                self._clear_job_preview()
            image = None
        elif following:
            image = self._job_frame(active)
        elif active is None and self.followed_job is not None:
            self._clear_job_preview()
            self.followed_job = None
        status = cast_job_status(active, jobs) if active else None
        caption=''
        if active:
            from .local_widgets import progress_text
            caption=active.title+' · '+progress_text(active.progress_event)
        key=(self.followed_job,self.source,movie,image.cacheKey() if image is not None else None,caption,status,active.eta_updated_at if active else None)
        server=self.server
        if key!=self.snapshot_key:
            self.snapshot_key=key
            if status:
                members = cast_members(active, jobs)
                elapsed = cast_elapsed(members, time.monotonic())
                status = dict(status, elapsed=round(elapsed), running=active.state == 'Rendering')
            if status and active.eta_seconds is not None and active.eta_updated_at is not None:
                status = dict(status, remaining=max(0, round(active.eta_seconds - (time.monotonic() - active.eta_updated_at))))
            if movie:
                self.snapshot = (dict(caption=caption, status=status, format='mp4', _movie=movie), b'')
            else:
                if image is None or image.isNull():
                    image=QImage(160,90,QImage.Format.Format_RGBA8888);image.fill(QColor('#101923'))
                if image.width()>960 or image.height()>540:
                    image=image.scaled(960,540,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
                image=image.convertToFormat(QImage.Format.Format_RGBA8888)
                self.snapshot=(dict(width=image.width(),height=image.height(),caption=caption,status=status,format='rgba'),bytes(image.constBits()))
            if server is not None and not server.closed.is_set():server.push(*self.snapshot)
        if self.device is None:
            return
        path=panel.pending_preview_path
        attached=not following and self.source=='video' and not panel._rendering and path and Path(path).suffix.lower() in {'.mp4','.mov','.mkv','.webm'} and Path(path).is_file()
        buffer = getattr(panel, '_memory_buffer', None)
        memory = (not following and self.source == 'video' and not panel._rendering and buffer is not None and buffer.isOpen())
        attached = bool(attached or memory)
        signature = ('memory', panel._source_generation) if memory else ('media', path) if attached else ('live',)
        if signature == self.signature:
            if attached and not self.busy:
                self.sync_receiver(panel)
            return
        if self.busy or time.monotonic() < self.retry_after:
            return
        self.media_url = None
        was_playing = panel.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        self.mute_local(bool(attached))
        self.signature=signature;self.busy=True;device=self.device;generation=self.generation;snapshot=self.snapshot
        position=panel.player.position()/1000
        existing=self.server
        panel_generation = panel._source_generation
        memory_data = buffer.data() if memory else None
        def connect():
            error='';created=None
            try:
                if generation!=self.generation or self.closed.is_set():return
                server=existing
                if server is None:
                    server=created=PreviewMediaServer();server.push(*snapshot)
                    if generation!=self.generation or self.closed.is_set():server.close();return
                    try:self.server_ready.emit(generation,server)
                    except RuntimeError:server.close();return
                address=device.cast_info.host
                with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as route:
                    route.connect((address,8009));host=route.getsockname()[0]
                device.wait(timeout=8)
                if generation!=self.generation or self.closed.is_set():return
                if attached:
                    server.media = bytes(memory_data) if memory_data is not None else Path(path)
                    media_url = server.url(host, f'media?source={generation}-{panel_generation}')
                    device.media_controller.play_media(media_url, mimetypes.guess_type(path)[0] or 'video/mp4',
                        title='Prompt Director · Video Preview', stream_type='BUFFERED',
                        current_time=position, autoplay=was_playing)
                    if generation == self.generation:
                        self.media_url = media_url
                else:
                    from pychromecast.controllers.dashcast import DashCastController
                    receiver=getattr(device,'_director_canvas_receiver',None)
                    if receiver is None:
                        receiver=DashCastController();device.register_handler(receiver);device._director_canvas_receiver=receiver
                    receiver.load_url(server.url(host,'canvas'),force=True)
            except Exception as failure:error='Chromecast: '+str(failure)[:180]
            finally:
                try:self.connection_done.emit(generation,error)
                except RuntimeError:pass
        threading.Thread(target=connect,daemon=True).start()

    def _accept_server(self,generation,server):
        if generation!=self.generation or self.closed.is_set() or self.device is None:
            threading.Thread(target=server.close,daemon=True).start();return
        self.server=server
        if self.snapshot is not None:server.push(*self.snapshot)
        if self.pending_browser:
            self.pending_browser = False
            self.open_in_browser()

    def _connection_done(self,generation,error):
        if generation!=self.generation:return
        self.busy=False
        if error:
            self.pending_browser = False
            self.status.emit(error);self.signature=None;self.retry_after=time.monotonic()+3
            self.mute_local(False)

    def stop(self):
        self._clear_job_preview()
        self.followed_job = None
        self.generation+=1;device=self.device;self.device=None;self.timer.stop()
        self.update_cast_button()
        self.busy=False;self.signature=None;self.snapshot=None;self.snapshot_key=None
        self.media_url = None
        self.mute_local(False)
        if device:
            def stop_device():
                with contextlib.suppress(Exception):device.quit_app()
            threading.Thread(target=stop_device,daemon=True).start()
        self.pending_browser = False
        if self.browser_view and not self.closed.is_set():
            self.timer.start()
            return
        server,self.server=self.server,None
        if server:threading.Thread(target=server.close,daemon=True).start()

    def close(self):
        self.closed.set();self.stop()
        self.commands.shutdown(wait=False, cancel_futures=True)
        def disconnect():
            if self.browser:self.browser.stop_discovery()
            for device in self.devices.values():
                with contextlib.suppress(Exception):device.disconnect()
        threading.Thread(target=disconnect,daemon=True).start()

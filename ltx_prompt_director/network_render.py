"""LAN inference transport. Model loading stays in the receiving Director's queue."""
from contextvars import ContextVar
from pathlib import Path
import base64
import contextlib
import ipaddress
import json
import os
import queue
import secrets
import socket
import threading
import time
from uuid import uuid4

REMOTE_TARGET=ContextVar('director_remote_render_target',default=None)
REMOTE_JOB_RECORD=ContextVar('director_remote_job_record',default=None)
REMOTE_DETACH=ContextVar('director_remote_detach',default=None)
SERVICE='_promptdirector._tcp.local.'
CHUNK=256*1024
MAX_FILE=4*1024**3
MEDIA={'.png','.jpg','.jpeg','.webp','.mp4','.mov','.mkv','.webm','.wav','.mp3','.flac','.ogg','.opus','.m4a','.rgb'}
VIDEO_ARTIFACTS={'.safetensors','.zip'}


def json_message(connection,value):connection.send(json.dumps(value,ensure_ascii=False))


def receive_json(connection,timeout=None):
    value=connection.recv(timeout=timeout)
    if not isinstance(value,str):raise ValueError('Expected a render protocol message.')
    result=json.loads(value)
    if not isinstance(result,dict):raise ValueError('Invalid render protocol message.')
    return result


def map_files(value,files,root=None,*,artifacts=False):
    if isinstance(value,dict):return {k:v if k in {'prompt','text','message','name','details','lyrics','language','schema','images'} else map_files(v,files,root,artifacts=artifacts) for k,v in value.items() if k not in {'hf_token','api_key','access_token','worker_job_id','job_dir'}}
    if isinstance(value,list):return [map_files(v,files,root,artifacts=artifacts) for v in value]
    if root is not None and isinstance(value,str) and value.startswith(('data:image/','data:video/','data:audio/')):
        import mimetypes
        header,encoded=value.split(',',1);suffix=mimetypes.guess_extension(header[5:].split(';')[0]) or ''
        if suffix=='.jpe':suffix='.jpg'
        if suffix not in MEDIA or ';base64' not in header:raise ValueError('Unsupported inline reference media.')
        data=base64.b64decode(encoded,validate=True)
        if len(data)>MAX_FILE:raise ValueError('Inline reference media is too large.')
        key=uuid4().hex;path=Path(root)/(key+suffix);path.write_bytes(data);files[key]=path
        return {'$asset':key}
    if isinstance(value,str) and 0<len(value)<4096 and Path(value).suffix.lower() in (MEDIA | VIDEO_ARTIFACTS if artifacts else MEDIA):
        try:
            path=Path(value)
            if path.is_file():
                key=uuid4().hex;files[key]=path
                return {'$asset':key}
        except OSError:pass
    return value


def restore_files(value,files):
    if isinstance(value,dict):
        if set(value)=={'$asset'}:return str(files[value['$asset']])
        result = {key:restore_files(item,files) for key,item in value.items()}
        # An uploaded data URI is now a host file. Normalize only transferred
        # image references, before the host checks every media path.
        if value.get('kind') == 'image':
            for original, ref in zip(value.get('references') or [], result.get('references') or []):
                if isinstance(original, dict) and isinstance(original.get('image'), dict) and set(original['image']) == {'$asset'}:
                    transferred = ref.pop('image')
                    if not ref.get('path'):
                        ref['path'] = transferred
        return result
    if isinstance(value,list):return [restore_files(item,files) for item in value]
    return value


def send_file(connection,key,path,cancel=None):
    path=Path(path);size=path.stat().st_size
    if size>MAX_FILE:raise ValueError('A network render file exceeds 4 GiB.')
    json_message(connection,dict(type='file',id=key,suffix=path.suffix.lower(),size=size))
    with path.open('rb') as stream:
        while data:=stream.read(CHUNK):
            if cancel is not None and cancel.is_set():raise InterruptedError('Network render cancelled.')
            connection.send(data)


def receive_file(connection,header,root,cancel=None,*,artifacts=False):
    size=header.get('size');suffix=header.get('suffix')
    if not isinstance(size,int) or not 0<=size<=MAX_FILE or suffix not in (MEDIA | VIDEO_ARTIFACTS if artifacts else MEDIA):raise ValueError('Invalid network render file.')
    path=Path(root)/(uuid4().hex+suffix)
    try:
        with path.open('wb') as stream:
            left=size
            while left:
                if cancel is not None and cancel.is_set():raise InterruptedError('Network render cancelled.')
                chunk=connection.recv(timeout=30)
                if not isinstance(chunk,bytes) or not chunk or len(chunk)>min(CHUNK,left):raise ValueError('Invalid network file chunk.')
                stream.write(chunk);left-=len(chunk)
        return path
    except BaseException:path.unlink(missing_ok=True);raise


def public_profile(profile):
    # Advertise only the model fields needed by the destination selector.
    fields={'video_model','video_encoder','video_vae','audio_vae','video_assets','video_variant',
            'upscale_model','upscale_tile','image_model','image_encoder','image_vae','image_assets','image_variant','flux_variant','pony_strength','pony_inpaint_strength','pony_cfg','video_width','video_height','video_duration','video_max_frames','gpu_vram_gib','audio_models','llm_model'}
    return {key:value for key,value in profile.items() if key in fields}


def remote_profile(profile,kind,mode=''):
    """Use server checkpoints and the client's authored size/steps/seed settings."""
    from .local_generation import workspace_video_profile
    result=dict(profile)
    if kind=='video' and mode:
        if mode not in {'fl2va','ref2va'}:raise ValueError('Unsupported MiniMax mode.')
        result=workspace_video_profile(result,{'engine':'minimax_frames' if mode=='fl2va' else 'minimax_references'})
    return result


def _run_legacy_request(request,target,on_event,cancel,timeout):
    from websockets.sync.client import connect
    from .local_generation import data_root
    from .project_paths import remote_directory
    root=remote_directory(uuid4().hex,REMOTE_JOB_RECORD.get())
    files={};payload=map_files({key:value for key,value in request.items() if key!='profile'},files,root)
    profile=request.get('profile',{})
    # Never send local model paths, adapters, credentials or arbitrary execution config.
    controls={key:value for key,value in profile.items() if key in {'video_steps','video_seed','video_sampler','video_attention_mode','video_sage_attention','video_preview_tiny','video_preview_mode','video_preview_every','image_width','image_height','steps','preview_every','image_preview_vae','h3_image_preview_tiny','upscale_tile'}}
    from .network_loras import edit_controls
    edit_controls(request, controls)
    payload['controls']=controls;payload['mode']=profile.get('video_variant','')
    start=time.monotonic()
    with connect(target['url'],open_timeout=8,close_timeout=2,max_size=CHUNK*2,proxy=None) as connection:
        json_message(connection,dict(type='render',token=target['token'],request=payload,files=len(files)))
        if files and on_event:on_event(dict(kind='progress',message='Sending inputs to host…'))
        for key,path in files.items():send_file(connection,key,path,cancel)
        incoming={}
        try:
            while True:
                if cancel is not None and cancel.is_set():
                    json_message(connection,dict(type='cancel'));raise InterruptedError('Network render cancelled.')
                if timeout and time.monotonic()-start>timeout:raise TimeoutError('Network rendering timed out.')
                try:message=receive_json(connection,.2)
                except TimeoutError:continue
                kind=message.get('type')
                if kind=='file':incoming[message['id']]=receive_file(connection,message,root,cancel,artifacts=True)
                elif kind=='event':
                    if on_event:on_event(restore_files(message['event'],incoming))
                elif kind=='result':return restore_files(message['result'],incoming)
                elif kind=='error':raise RuntimeError(message.get('message','Network rendering failed.'))
        finally:
            if cancel is not None and cancel.is_set():
                with contextlib.suppress(Exception):json_message(connection,dict(type='cancel'))


class ClientDetached(InterruptedError):
    pass


def _detaching():
    event=REMOTE_DETACH.get()
    return event is not None and event.is_set()


def cancel_remote(target,request_id):
    from websockets.sync.client import connect
    with connect(target['url'],open_timeout=3,close_timeout=1,proxy=None) as connection:
        json_message(connection,dict(type='cancel',token=target['token'],request_id=request_id))
        return receive_json(connection,3).get('type') in {'cancelled','not_found'}


def probe_remote(target,request_id):
    from websockets.sync.client import connect
    if target.get('manual_endpoint') or not target.get('token'):
        target.update(resolve_saved_target(target))
    with connect(target['url'],open_timeout=3,close_timeout=1,proxy=None) as connection:
        json_message(connection,dict(type='resume',token=target['token'],request_id=request_id,probe=True))
        return receive_json(connection,3).get('type')=='accepted'


def resolve_saved_target(target):
    """Refresh a session at the job's saved endpoint, without multicast."""
    from websockets.sync.client import connect
    with connect(target['url'],open_timeout=3,close_timeout=1,proxy=None) as connection:
        json_message(connection,dict(type='discover'))
        hello=receive_json(connection,3)
    if hello.get('protocol')!=1 or not hello.get('token') or not hello.get('id'):
        raise ValueError('This address is not a compatible Director render host.')
    result={**target,'id':hello['id']+'.'+SERVICE,'name':target.get('name') or hello['name'],
            'token':hello['token']}
    result.pop('offline',None)
    with connect(result['url'],open_timeout=3,close_timeout=1,proxy=None) as connection:
        json_message(connection,dict(type='describe',token=result['token']))
        description=receive_json(connection,5)
    result.update(profile=description['profile'],features=description.get('features',[]))
    return result


def run_remote_request(request,target,on_event,cancel,timeout):
    from websockets.sync.client import connect
    from websockets.exceptions import ConnectionClosed,InvalidHandshake
    from .local_generation import data_root
    from .remote_jobs import FEATURE,read_receipt,save_receipt
    if on_event:
        on_event(dict(kind='progress', message='Connecting to host…'))
    target=dict(target);record=REMOTE_JOB_RECORD.get()
    if target.get('manual_endpoint') or not target.get('token'):
        target=resolve_saved_target(target)
    if target.get('offline'):
        raise ConnectionError(f"Render host {target['name']} is offline.")
    directory = request.get('job_dir') if request.get('kind')=='video' else None
    if record and record.get('portable', {}).get('input_bundle'):
        from .video_job_bundle import job_directory
        directory = job_directory(record['id'])
    if directory:
        from .video_job_bundle import store_remote_artifacts
        request = {**request, 'transport_video_artifacts': True, 'stream_conditioning_frames': True}
    def deliver_event(event):
        if directory and event.get('kind') == 'artifact':
            event = store_remote_artifacts(Path(directory), event)
        if on_event:
            on_event(event)

    request_id=(record or {}).get('portable',{}).get('remote_request_id') or uuid4().hex
    resume_only=bool((record or {}).get('portable',{}).get('remote_resume_only'))
    if resume_only:target['features']=list(set(target.get('features',[]))|{FEATURE})
    receipt=read_receipt(request_id) if record else None
    if receipt and receipt.get('status')=='downloaded':
        result=receipt.get('result',{})
        paths=[result.get('path')] if result.get('path') else [path for path in result.values() if isinstance(path,str)]
        if paths and all(Path(path).is_file() for path in paths):return result
    if 'features' not in target:
        with connect(target['url'],open_timeout=8,close_timeout=1,proxy=None) as connection:
            json_message(connection,dict(type='describe',token=target['token']))
            target['features']=receive_json(connection,10).get('features',[])
    from .revision_network import FEATURE as REVISION_FEATURE, send_backup
    backup = Path(directory) if directory and (Path(directory)/'Group.LTXD').exists() else None
    if backup and not resume_only and REVISION_FEATURE not in target['features']:
        raise ValueError('Update the Director render host to enable verified project backups.')
    if FEATURE not in target['features']:
        result = _run_legacy_request(request,target,deliver_event,cancel,timeout)
        return store_remote_artifacts(Path(directory), result) if directory else result
    receipt=receipt or dict(request_id=request_id,record=record,target={'name':target.get('name'),'url':target['url']},status='created')
    if record:save_receipt(request_id,receipt)  # durable identity before host submission
    from .project_paths import remote_directory
    root=remote_directory(request_id,record)
    files={};payload={} if resume_only else map_files({key:value for key,value in request.items() if key!='profile'},files,root)
    profile=request.get('profile',{})
    payload['controls']={key:value for key,value in profile.items() if key in {'video_steps','video_seed','video_sampler','video_attention_mode','video_sage_attention','video_preview_tiny','video_preview_mode','video_preview_every','image_width','image_height','steps','preview_every','image_preview_vae','h3_image_preview_tiny','upscale_tile'}}
    from .network_loras import edit_controls
    edit_controls(request, payload['controls'])
    payload['mode']=profile.get('video_variant','')
    action='resume';started=time.monotonic();announced=False
    try:
        while not timeout or time.monotonic()-started<timeout:
            if _detaching():raise ClientDetached('Client detached; the host render continues.')
            if cancel is not None and cancel.is_set():raise InterruptedError('Network render cancelled.')
            try:
                with connect(target['url'],open_timeout=5,close_timeout=1,max_size=CHUNK*2,proxy=None) as connection:
                    message=dict(type=action,token=target['token'],request_id=request_id)
                    if action=='render':
                        message.update(request=payload,files=len(files))
                        if record and record.get('project_id'):
                            from .revision_store import identity
                            message['clientProject'] = identity(record['project_id'])
                            if record.get('render_group') is not None:
                                message['clientGroup']=int(record['render_group'])
                        if backup:
                            from .revision_assets import project_root
                            message['backupGuid'] = project_root(backup).name[-33:-1]
                    json_message(connection,message)
                    if action=='render':
                        shared = {}
                        if backup:
                            if on_event:on_event(dict(kind='progress',message='Verifying host project backup…'))
                            shared = send_backup(connection,backup,cancel,files)
                        if files and on_event:on_event(dict(kind='progress',message='Sending inputs to host…'))
                        for key,path in files.items():
                            if key not in shared:send_file(connection,key,path,cancel)
                    incoming={}
                    while True:
                        if _detaching():raise ClientDetached('Client detached; the host render continues.')
                        if cancel is not None and cancel.is_set():raise InterruptedError('Network render cancelled.')
                        if timeout and time.monotonic()-started>=timeout:raise RuntimeError('Remote monitoring timed out; the host job is retained.')
                        try:message=receive_json(connection,.2)
                        except TimeoutError:continue
                        kind=message.get('type')
                        if kind=='not_found':
                            if resume_only:
                                receipt.update(status='failed',message='The original host job is unavailable; use Render Again to submit a new job.')
                                if record:save_receipt(request_id,receipt)
                                raise RuntimeError(receipt['message'])
                            action='render';break
                        if kind=='accepted':
                            action='resume';announced=False
                            receipt.update(status='submitted',host_job_id=message.get('job_id'))
                            if record:save_receipt(request_id,receipt)
                        elif kind=='file':incoming[message['id']]=receive_file(connection,message,root,cancel,artifacts=True)
                        elif kind=='event':
                            deliver_event(restore_files(message['event'],incoming))
                        elif kind=='result':
                            result=restore_files(message['result'],incoming)
                            if directory:
                                result = store_remote_artifacts(Path(directory), result)
                            elif record and result.get('path') and Path(result['path']).parent == root:
                                source = Path(result['path'])
                                output = root.parent.parent / 'Outputs' / ('Output' + source.suffix)
                                output.parent.mkdir(exist_ok=True)
                                source.replace(output)
                                result['path'] = str(output)
                            receipt.update(status='downloaded',result=result)
                            if record:save_receipt(request_id,receipt)
                            with contextlib.suppress(Exception):json_message(connection,dict(type='ack'))
                            return result
                        elif kind=='error':
                            if message.get('retry_resume'):action='resume';break
                            receipt.update(status='failed',message=message.get('message','Network render failed.'))
                            if record:save_receipt(request_id,receipt)
                            raise RuntimeError(receipt['message'])
            except (ConnectionClosed,InvalidHandshake,OSError,TimeoutError) as error:
                action='resume'
                if not announced and on_event:
                    on_event(dict(kind='progress',message='Reconnecting · host render continues',eta_seconds=None))
                    announced=True
                if cancel is not None:cancel.wait(1)
                else:threading.Event().wait(1)
        raise RuntimeError('Remote monitoring timed out; the host job is retained.')
    except InterruptedError:
        if _detaching():raise ClientDetached('Client detached; the host render continues.')
        receipt['status']='cancel_requested'
        if record:save_receipt(request_id,receipt)
        with contextlib.suppress(Exception):
            if cancel_remote(target,request_id):
                receipt['status']='cancelled'
                if record:save_receipt(request_id,receipt)
        raise


from PySide6.QtCore import QObject,Signal,QTimer
from PySide6.QtWidgets import QComboBox,QHBoxLayout,QWidget


class NetworkRenderController(QObject):
    gpu_detected=Signal(float)
    submit_requested=Signal(object)
    cancel_requested=Signal(str)
    peer_found=Signal(object)
    peer_removed=Signal(str)
    status=Signal(str)
    manual_checked=Signal(object)
    def __init__(self,owner):
        super().__init__(owner);self.owner=owner;self.id=uuid4().hex;self.token=secrets.token_urlsafe(24)
        self.name=socket.gethostname();self.peers={};self.server=None;self.zeroconf=None;self.browser=None;self.service=None
        self.closed=threading.Event();self.inbound={}
        self.detached={};self.detached_lock=threading.Lock()
        from .network_settings import PORT_KEY,DEFAULT_PORT
        self.listen_port=int(owner.settings.value(PORT_KEY,DEFAULT_PORT))
        self._manual_generation=0;self._manual_busy=False;self._manual_ids={}
        self.manual_checked.connect(self._manual_result)
        self.combo=QComboBox();self.combo.setObjectName('renderDestination');self.combo.addItem('Generate locally',None)
        self.combo.setToolTip('Destination for local video, image, audio and writing models')
        row=QWidget();self.destination_layout=QHBoxLayout(row);self.destination_layout.setContentsMargins(0,0,0,0);self.destination_layout.setSpacing(5)
        self.destination_layout.addWidget(self.combo,1);owner.render_queue_panel.controls.layout().insertWidget(0,row)
        self.submit_requested.connect(self._submit);self.cancel_requested.connect(owner.render_queue.cancel_job)
        self.peer_found.connect(self._peer);self.peer_removed.connect(self._remove)
        self.status.connect(lambda message:owner.statusBar().showMessage(message,8000))
        self.local_vram = 0.
        self.gpu_detected.connect(self.set_local_gpu)
        self.combo.currentIndexChanged.connect(self._destination_changed)
        self.restore_destination()
        owner.render_queue.changed.connect(self._queue_changed)
        self.start()
        self.manual_timer=QTimer(self);self.manual_timer.setInterval(15000)
        self.manual_timer.timeout.connect(self._poll_manual);self.manual_timer.start()
        QTimer.singleShot(0,self._poll_manual)

    def reload_manual_hosts(self):
        self._manual_generation+=1
        for key in self._manual_ids.values():self.peers.pop(key,None)
        self._manual_ids.clear();self._sync_destinations();self._poll_manual()

    def _poll_manual(self):
        if self.closed.is_set() or self._manual_busy:return
        from .network_settings import saved_hosts,host_url
        rows=saved_hosts(self.owner.settings)
        if not rows:return
        generation=self._manual_generation;self._manual_busy=True
        def probe():
            targets=[]
            for row in rows:
                if self.closed.is_set():break
                try:
                    target=resolve_saved_target(dict(name=row.get('name',''),
                        url=host_url(row['address'],row['port']),manual_endpoint=True))
                    if target['id']!=self.id+'.'+SERVICE:targets.append(target)
                except Exception:continue
            with contextlib.suppress(RuntimeError):self.manual_checked.emit((generation,targets))
        threading.Thread(target=probe,daemon=True).start()

    def _manual_result(self,result):
        self._manual_busy=False
        if self.closed.is_set():return
        generation,targets=result
        if generation!=self._manual_generation:self._poll_manual();return
        for key in self._manual_ids.values():self.peers.pop(key,None)
        self._manual_ids={target['url']:target['id'] for target in targets}
        for target in targets:
            self.peers[target['id']]=target
            self.peer_found.emit(target)
        self._sync_destinations()

    @property
    def target(self):return self.combo.currentData() or None

    def _destination_changed(self):
        self.destination_name = (self.target or {}).get('name', '')
        settings = self.owner.settings
        settings.setValue('renderDestination/last', self.destination_name)
        if self.owner.current_project_id:
            settings.setValue('renderDestination/projects/' + self.owner.current_project_id, self.destination_name)
        self.owner.queue_settings_sync()
        self.owner.mark_dirty()
        self.update_gpu_indicator()
        self.owner.update_render_controls()

    def restore_destination(self, name=None, project_id=None):
        settings = self.owner.settings
        if name is None:
            name = settings.value('renderDestination/last', '')
        if project_id:
            name = settings.value('renderDestination/projects/' + str(project_id), name)
        self.destination_name = str(name or '')
        self._sync_destinations()

    def _sync_destinations(self):
        # Discovery IDs and tokens change on host restart. Match the saved hostname
        # but always use the connection details from the current discovery record.
        selected_id = (self.target or {}).get('id')
        blocked = self.combo.blockSignals(True)
        try:
            self.combo.clear()
            self.combo.addItem('Generate locally', None)
            match = 0
            for target in self.peers.values():
                self.combo.addItem('Generate on ' + target['name'], target)
                if target['name'] == self.destination_name and (not match or target['id'] == selected_id):
                    match = self.combo.count()-1
            self.combo.setCurrentIndex(match)
        finally:
            self.combo.blockSignals(blocked)
        self.update_gpu_indicator()
        if getattr(self.owner, 'network_render', None) is self:
            self.owner.update_render_controls()

    def set_local_gpu(self, gib):
        self.local_vram = gib
        self.update_gpu_indicator()

    def update_gpu_indicator(self):
        selector = getattr(self.owner, 'canvas_selector', None)
        if selector:
            target = self.target
            if target:
                selector.set_gpu(target.get('profile', {}).get('gpu_vram_gib'), target['name'])
            else:
                selector.set_gpu(self.local_vram, 'Local GPU')

    def client_profile(self,kind):
        from .local_generation import load_profile
        value=load_profile(self.owner.settings)
        if not self.target:return value
        server=self.target.get('profile',{})
        if 'video_max_frames' not in server:value.pop('video_max_frames',None)
        if kind == 'image':
            from .local_generation import flux_edit_variant
            value['flux_variant'] = flux_edit_variant(server)
        # Keep authored rendering controls while identifying the host's models.
        for key in ('video_model','video_encoder','video_vae','audio_vae','video_assets','image_model','image_encoder','image_vae','image_assets','image_variant','flux_variant','pony_strength','pony_inpaint_strength','pony_cfg','video_variant','video_width','video_height','video_duration','video_max_frames'):
            if key in server:value[key]=server[key]
        return value

    def group_profile(self,profile,definition):
        from .local_generation import workspace_video_profile
        if not self.target:return workspace_video_profile(profile,definition)
        mode={'minimax_frames':'fl2va','minimax_references':'ref2va'}.get(definition.get('engine'))
        result=dict(profile)
        if mode:
            result['video_variant']=mode
            result['video_model']=f'network_minimax_{mode}_pruned.safetensors'
        return result

    def validate(self,profile,kind):
        from .local_generation import validate_profile
        if self.target and self.target.get('offline'):
            raise ValueError(f"Render host {self.destination_name} is offline.")
        if not self.target:validate_profile(profile,kind)
        elif not self.target.get('profile',{}).get(kind+'_model'):raise ValueError('Configure this model on '+self.target['name']+' first.')

    def start(self):threading.Thread(target=self._serve,daemon=True).start()

    def _serve(self):
        try:
            from .local_generation import gpu_memory
            self.gpu_detected.emit(gpu_memory()['total_gb'])
            from websockets.sync.server import serve
            import psutil
            addresses=[socket.inet_aton(row.address) for rows in psutil.net_if_addrs().values() for row in rows
                       if row.family==socket.AF_INET and not row.address.startswith('127.')]
            self.server=serve(self._connection,'0.0.0.0',self.listen_port,max_size=CHUNK*2,open_timeout=8,close_timeout=2)
            port=self.server.socket.getsockname()[1]
            try:
                from zeroconf import Zeroconf,ServiceInfo,ServiceBrowser
                self.zeroconf=Zeroconf()
                self.service=ServiceInfo(SERVICE,self.id+'.'+SERVICE,addresses=addresses or [socket.inet_aton('127.0.0.1')],port=port,
                    properties={'name':self.name,'id':self.id,'token':self.token,'protocol':'1'})
                self.zeroconf.register_service(self.service)
                controller=self
                class Listener:
                    def add_service(self,zc,kind,name):controller._discover(zc,kind,name)
                    def update_service(self,zc,kind,name):controller._discover(zc,kind,name)
                    def remove_service(self,zc,kind,name):controller.peer_removed.emit(name)
                self.browser=ServiceBrowser(self.zeroconf,SERVICE,Listener())
            except Exception as error:
                self.status.emit('Automatic render host discovery unavailable: '+str(error)[:160])
            if self.closed.is_set():return
            self.server.serve_forever()
        except Exception as error:
            if not self.closed.is_set():self.status.emit('Network rendering unavailable: '+str(error)[:180])
        finally:
            if self.zeroconf:
                if self.service:
                    with contextlib.suppress(Exception):self.zeroconf.unregister_service(self.service)
                self.zeroconf.close()

    def _discover(self,zc,kind,name):
        if name==self.id+'.'+SERVICE or self.closed.is_set():return
        def resolve():
            try:
                from websockets.sync.client import connect
                info=zc.get_service_info(kind,name,timeout=1500)
                if info is None or info.properties.get(b'protocol')!=b'1':return
                addresses=info.parsed_addresses()
                if not addresses:return
                target=dict(id=name,name=info.properties[b'name'].decode(),token=info.properties[b'token'].decode(),url=f'ws://{addresses[0]}:{info.port}')
                with connect(target['url'],open_timeout=3,close_timeout=1,proxy=None) as connection:
                    json_message(connection,dict(type='describe',token=target['token']))
                    description=receive_json(connection,5)
                    target['profile']=description['profile'];target['features']=description.get('features',[])
                self.peer_found.emit(target)
            except Exception:pass
        threading.Thread(target=resolve,daemon=True).start()

    def _peer(self,target):
        if self.closed.is_set():return
        saved=self.peers.get(target['id'],{})
        if saved.get('manual_endpoint'):return
        self.peers[target['id']]=target
        self._sync_destinations()

    def _remove(self,key):
        self.peers.pop(key,None)
        self._sync_destinations()

    def _stream_detached(self,connection,mailbox):
        cursor=0
        while not self.closed.is_set():
            try:
                command=receive_json(connection,.02)
                if command.get('type')=='cancel':
                    if mailbox.job_id:self.cancel_requested.emit(mailbox.job_id)
                    mailbox.acknowledged=True
                    json_message(connection,dict(type='cancelled'));return
                if command.get('type')=='ack':mailbox.acknowledged=True;return
            except TimeoutError:pass
            for sequence,kind,value in mailbox.updates(cursor):
                if kind=='retry':json_message(connection,dict(type='not_found'));return
                if kind=='error':json_message(connection,dict(type='error',message=str(value)));return
                outgoing={}
                artifacts = kind == 'result' or kind == 'event' and value.get('kind') == 'artifact'
                encoded=map_files(value,outgoing,artifacts=artifacts)
                if kind == 'result' and outgoing:
                    json_message(connection, dict(type='event', event=dict(kind='progress', message='Receiving output…')))
                for key,path in outgoing.items():send_file(connection,key,path)
                if kind=='result':
                    json_message(connection,dict(type='result',result=encoded))
                    if getattr(mailbox,'legacy',False):mailbox.acknowledged=True;return
                    try:
                        ack=receive_json(connection,5)
                        if ack.get('type')=='ack':mailbox.acknowledged=True
                    except Exception:pass
                    return
                json_message(connection,dict(type='event',event=encoded));cursor=sequence

    def _connection(self,connection):
        job_id=None;mailbox=None;reserved=False
        try:
            if not ipaddress.ip_address(connection.remote_address[0]).is_private:raise ValueError('Network rendering is limited to the LAN.')
            message=receive_json(connection,8)
            if message.get('type')=='discover':
                # Same private-network session information as the mDNS record.
                json_message(connection,dict(protocol=1,id=self.id,name=self.name,token=self.token));return
            if not secrets.compare_digest(str(message.get('token','')),self.token):raise ValueError('Unknown Director session.')
            from .remote_jobs import DetachedJob,FEATURE
            kind=message.get('type');request_id=message.get('request_id') or uuid4().hex
            from uuid import UUID
            UUID(request_id)
            from .project_paths import library, media_job
            from .revision_network import FEATURE as REVISION_FEATURE, receive_backup, send_matches
            if kind=='find-revision':
                from .local_generation import data_root
                send_matches(connection,library()/'Network',message)
                return
            if kind in {'resume','cancel'}:
                with self.detached_lock:mailbox=self.detached.get(request_id)
                if mailbox is None:json_message(connection,dict(type='not_found'));return
                if kind=='cancel':
                    if mailbox.job_id:self.cancel_requested.emit(mailbox.job_id)
                    mailbox.acknowledged=True
                    json_message(connection,dict(type='cancelled'));return
                json_message(connection,dict(type='accepted',request_id=request_id,job_id=mailbox.job_id))
                if message.get('probe'):return
                self._stream_detached(connection,mailbox);return
            response=queue.Queue();self.submit_requested.emit(dict(type='profile',response=response))
            # Only QSettings reads belong to Qt. Resolve paths on this connection thread.
            profile_json, audio_json, vram = response.get(timeout=10)
            from .local_generation import decode_profile
            from .audio_generation import decode_audio_settings, validate_audio
            audio = decode_audio_settings(audio_json)
            config = dict(decode_profile(profile_json), gpu_vram_gib=vram, audio_settings=audio)
            if kind == 'describe':
                config['audio_models'] = []
                for audio_kind, settings in audio.items():
                    try:
                        validate_audio(settings, audio_kind)
                    except ValueError:
                        continue
                    config['audio_models'].append(audio_kind)
            if kind == 'image_loras':
                from .network_loras import send_tiles
                send_tiles(connection, config, message.get("variant"))
                return
            if kind=='describe':json_message(connection,dict(profile=public_profile(config),features=[FEATURE,REVISION_FEATURE]));return
            if kind!='render':raise ValueError('Unsupported network render command.')
            with self.detached_lock:
                if request_id in self.detached:
                    json_message(connection,dict(type='error',message='Job already exists; reconnect to its request ID.',retry_resume=True));return
                mailbox=DetachedJob(request_id);mailbox.legacy=not message.get("request_id")
                self.detached[request_id]=mailbox;reserved=True
                delivered=[key for key,value in self.detached.items() if value.acknowledged and value.terminal]
                for key in delivered[:-100]:self.detached.pop(key,None)
            request=message.get('request',{})
            if request.get('kind') not in {'image','video','text','audio'}:raise ValueError('Unsupported network render model.')
            from .local_generation import data_root,validate_profile
            if message.get('backupGuid') and request['kind']=='video':
                root = receive_backup(connection,library()/'Network',message['backupGuid'])
            else:
                guid = UUID(message['clientProject']).hex if message.get('clientProject') else ''
                root=media_job(dict(id=UUID(request_id).hex,project_id=guid,render_group=message.get('clientGroup'),kind=request['kind'].title()),
                               root=library()/'Network',category='network-inputs')
            count=message.get('files',0)
            if not isinstance(count,int) or not 0<=count<=128:raise ValueError('Invalid reference file count.')
            files={}
            if message.get('backupGuid') and request['kind']=='video':
                from .revision_store import read
                from .revision_assets import project_root
                files = {k:project_root(root)/'Assets'/v for k,v in read(root/'SharedInputs.json',{}).items()}
            if len(files)>count:
                raise ValueError('Invalid shared input count')
            shared_inputs = set(files)
            for _ in range(count-len(files)):
                header=receive_json(connection,30)
                if header.get('type')!='file':raise ValueError('Expected reference media.')
                files[header['id']]=receive_file(connection,header,root)
            request=restore_files(request,files)
            known={str(path) for path in files.values()}
            def validate_media(value,key=''):
                if isinstance(value,dict):
                    for child,item in value.items():validate_media(item,child)
                elif isinstance(value,list):
                    for item in value:validate_media(item,key)
                elif key in {'sample','source','mask','path','audio_path','image','video','audio','references','reference_images','referenceImages'} and isinstance(value,str) and value:
                    if value not in known and not value.startswith(('data:image/','data:video/','data:audio/')):
                        raise ValueError('Reference media must be transferred from the submitting Director.')
            validate_media(request)
            controls=request.pop('controls',{});mode=request.pop('mode','')
            config=remote_profile(config,request['kind'],mode)
            allowed={'video_steps','video_seed','video_sampler','video_attention_mode','video_sage_attention','video_preview_tiny','video_preview_mode','video_preview_every','image_width','image_height','steps','preview_every','image_preview_vae','h3_image_preview_tiny','upscale_tile'}
            config.update({key:value for key,value in controls.items() if key in allowed})
            if request['kind'] == 'image' and request.get('operation') in ('image_edit', 'image_generation'):
                from .network_loras import apply_edit
                apply_edit(config, controls)
            audio_settings = config.pop('audio_settings', {})
            audio_kind = request.get('audio_kind')
            if request['kind'] == 'audio':
                from .audio_generation import validate_audio
                if audio_kind not in audio_settings:
                    raise ValueError('Unknown audio model.')
                audio_config = audio_settings[audio_kind]
                validate_audio(audio_config, audio_kind)
                if audio_kind == 'dialog' and request.get('sample') not in known:
                    raise ValueError('Transfer a voice sample for dialogue.')
                config = dict(python=audio_config['python'], device=audio_config.get('device', 'cuda'))
            elif request['kind'] == 'image' and request.get('operation') == 'upscale':
                if request.get('scale') not in (2,4):raise ValueError('Choose 2× or 4× image upscaling.')
            else:
                validate_profile(config,request['kind'])
            if request['kind'] == 'video':
                from .local_generation import validate_video_limits
                validate_video_limits(config, request['width'], request['height'], request['duration'],frame_count=request.get('frame_count'))
            # Build a strict request, excluding caller-controlled runtime/execution paths.
            allowed_request={'kind','operation','guidance_scale','scale','prompt','source','mask','references','width','height','duration','frame_count','steps','seed','segments','conditioning','reference_images','referenceImages','fps','audio','transition','continuation'}
            if request['kind'] == 'audio':
                allowed_request = {'kind','audio_kind','prompt','lyrics','language','duration','seed','steps','emotion','emotion_strength','speed','sample'}
            elif request['kind'] == 'text':
                allowed_request = {'kind','prompt','images','schema'}
            transport_artifacts = request['kind'] == 'video' and request.get('transport_video_artifacts') is True
            stream_frames = request.get('stream_conditioning_frames') is True
            request={key:value for key,value in request.items() if key in allowed_request}
            if transport_artifacts:
                request['transport_video_artifacts'] = True
                request['stream_conditioning_frames'] = stream_frames
            if request['kind'] in ('image','audio'):
                root = root / 'Outputs'
                root.mkdir(exist_ok=True)
            request['job_dir'] = str(root)
            if request['kind'] == 'audio':
                request['audio_config'] = audio_config
            request['profile']=config
            events=mailbox;accepted=queue.Queue()
            self.submit_requested.emit(dict(type='render',request=request,events=events,accepted=accepted,
                                            uploads=tuple(v for k,v in files.items() if k not in shared_inputs)))
            job_id=accepted.get(timeout=10);mailbox.job_id=job_id
            json_message(connection,dict(type='accepted',request_id=request_id,job_id=job_id))
            self._stream_detached(connection,mailbox)
        except Exception as error:
            with contextlib.suppress(Exception):json_message(connection,dict(type='error',message=str(error)[:500]))
        finally:
            # Losing a subscriber must never cancel an accepted host render.
            if reserved and mailbox is not None and mailbox.job_id is None:
                with self.detached_lock:
                    if self.detached.get(mailbox.request_id) is mailbox:self.detached.pop(mailbox.request_id,None)
                mailbox.put(('retry',None))

    def _submit(self,message):
        if message['type']!='render':
            from .audio_generation import KEY
            from .local_generation import PROFILE_KEY
            settings = self.owner.settings
            message['response'].put((settings.value(PROFILE_KEY, '{}'),
                                     settings.value(KEY, '{}'), self.local_vram))
            return
        request=message['request'];events=message['events']
        def progress(event):events.put(('event',event))

        uploads = tuple(message.get('uploads', ()))
        def discard_uploads():
            for path in uploads:
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)

        def operation():
            result = self._run_host_request(request,cancel)
            if request['kind'] in ('image','audio') and result.get('path') and not cancel.is_set():
                from .project_paths import job_id
                from .group_storage import finalize, translate
                folder=Path(request['job_dir']).parent
                if folder.parent.name=='.pending':
                    published=finalize(folder.parents[2],folder,job_id(folder),category='network-inputs')
                    result=translate(result,folder,published)
            if request.get('job_dir') and (Path(request['job_dir'])/'AssetMap.json').exists() and not cancel.is_set():
                from .revision_network import host_result
                result = host_result(Path(request['job_dir']),result)
            return result

        # A cancelled host tile can be re-cued with the same uploaded media.
        # Release the files when the last recipe using this operation is gone.
        import weakref
        weakref.finalize(operation, discard_uploads)

        def cancelled():
            events.put(('error', 'Remote render cancelled.'))

        from .audio_generation import NAMES
        model = {'video': 'MiniMax H3', 'image': {'h3_image':'MiniMax H3-Image','pony':'Pony'}.get(request['profile'].get('image_variant'),'Flux 2 Klein'), 'text': request['profile'].get('llm_model', ''),
                 'audio': NAMES.get(request.get('audio_kind'), '')}[request['kind']]
        if request.get('operation') == 'upscale':model='Real-ESRGAN'
        cancel=threading.Event()
        job=self.owner.render_queue.enqueue(operation,(),lambda result:events.put(('result',result)),lambda error:events.put(('error',error)),
            title='Network render · '+self.name,source='local',model=model,
            kind=request['kind'].title(),mode=request['profile'].get('video_variant','') if request['kind']=='video' else '',
            progress=progress,cancel=cancel,cancelled=cancelled)
        events.job_id=job.id
        self.inbound[job.id]=(job,events);message['accepted'].put(job.id);self._queue_changed()
        self.owner.render_queue_dock.show()

    def _run_host_request(self,request,cancel):
        from .local_generation import LOCAL_PROGRESS,run_request
        return run_request(request,on_event=LOCAL_PROGRESS.get(),cancel=cancel)

    def _queue_changed(self):
        for key,(job,events) in tuple(self.inbound.items()):
            if job.state=='Waiting':events.put(('event',dict(kind='progress',message=job.message or 'Pending on '+self.name)))
            elif job.state not in {'Rendering','Cancelling'}:self.inbound.pop(key,None)

    def close(self):
        self.closed.set()
        self.manual_timer.stop()
        for key in tuple(self.inbound):self.owner.render_queue.cancel_job(key)
        if self.server:self.server.shutdown()
        if self.browser:self.browser.cancel()

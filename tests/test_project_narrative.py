"""One native generate/refine and archive round trip with a fixture writing model."""
import copy
import json
import time
import wave
import re
from unittest.mock import patch

from pathlib import Path
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent, QImage
from PySide6.QtWidgets import QApplication, QInputDialog, QToolButton
from ltx_prompt_director.blend_timing import blend_frame_halves
from ltx_prompt_director import ai, response_schemas, ui
from ltx_prompt_director.models import Segment
from ltx_prompt_director.project_archive import save_project_archive
from ltx_prompt_director.shot_sequence import shot_layout


def test_project_narrative(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    requests = []
    media_requests = []
    def response(images, provider, model, key, rules, timeout):
        schema = response_schemas.current()
        requests.append((schema['title'],rules))
        media_requests.append(images)
        def fill(item, name=''):
            if name == 'outline_markdown':
                return f'**Journey {len(requests)}**\n\n- The courier returns.'
            if name == 'projectName':
                return None
            if item['type']=='object':
                return {k:fill(v,k) for k,v in item['properties'].items()}
            if item['type']=='array':
                return [fill(item['items']) for _ in range(min(2,item['maxItems']))]
            if item['type']=='number':
                return 1
            return 'Story '+str(len(requests))+' '+name
        if schema['title'] == 'narrative_pacing':
            return json.dumps(dict(groups=[dict(action='Brief reveal',seconds=4),dict(action='Journey home',seconds=11)]*6))
        if schema['title'] == 'narrative_outline' and provider == 'chatgpt':
            limits = json.loads(re.search(r'Limits by ID: (\{[^}]+\})',rules)[1])
            return json.dumps(dict(groups=[dict(id=k, story='Story '+k, add=[dict(name='Closing', weight=1)] if n else []) for k,n in limits.items()]))
        result = fill(schema)
        if 'unified_beats' in result:
            result['unified_beats'] = {key:'[Shot 1] At 00:59.000, '+body for key,body in result['unified_beats'].items()}
        return json.dumps(result)
    monkeypatch.setattr(ai, '_provider_raw_impl', response)
    def until(condition):
        deadline=time.monotonic()+15
        while not condition() and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(.01)
        assert condition()
    with patch.object(ui.MainWindow, 'restore_startup_workspace'):
        w=ui.MainWindow()
    w._close_saves_queued=True
    monkeypatch.setattr(w, 'ai_credentials', lambda *args, **kwargs: ('chatgpt','fixture','fixture'))
    try:
        w.set_project_type('minimax_frames')
        first=Segment('Opening','','','text','text','A quiet beginning.',5)
        second=Segment('Middle','','','text','text','A change.',4,render_group=1)
        w.segments=[first,second]
        context=w.capture_render_group()
        context.update(projectType='ltx',workspaceDefinition=copy.deepcopy(w.workspace_definitions['ltx']))
        w.render_group_options['1']=dict(context=context,requestedLength=4,blend='cut')
        w.requested_length.setValue(5)
        w.refresh_timeline()
        w.initialize_empty_library_project(None)
        dock=w.narrative_panel
        dock.toggleViewAction().trigger()
        dock.story.setPlainText('A courier loses a letter, finds its recipient, and returns home.')
        assert dock.story.find('courier')
        next(b for b in dock.findChildren(QToolButton) if b.accessibleName()=='Bold').click()
        notes=dock.settings()['story']
        assert '**courier**' in notes
        picture=tmp_path/'letter.png'
        bitmap=QImage(18,12,QImage.Format.Format_RGB32)
        bitmap.fill(Qt.GlobalColor.blue)
        assert bitmap.save(str(picture))
        mime=QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(picture))])
        event=QDropEvent(QPointF(2,2),Qt.DropAction.CopyAction,mime,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier)
        dock.picture.dropEvent(event)
        until(lambda: dock.picture.value is not None)
        score = tmp_path/'pulse.wav'
        with wave.open(str(score), 'wb') as stream:
            stream.setparams((1,2,8000,0,'NONE',''))
            stream.writeframes((b'\x00\x00'*3600 + b'\x00\x55'*400)*12)
        mime.setUrls([QUrl.fromLocalFile(str(score))])
        dock.score.dropEvent(event)
        until(lambda: dock.score.value is not None)
        assert dock.score.value['cues'][0]['accents_s']
        dock.runtime.minutes.setValue(1)
        dock.runtime.seconds.setValue(40)
        assert dock.runtime.value()==100
        dock.generate.click()
        until(lambda: not w.ai_busy)
        assert dock.status.text().startswith('Updated'),dock.status.text()
        assert len(w.render_groups())>2
        assert first.kind=='image' and first.role=='start'
        assert Path(first.media_path).read_bytes()==picture.read_bytes()
        assert media_requests[1][0]['image'].startswith('data:image/png;')
        assert media_requests[2] and not media_requests[3]
        assert dock.settings()['story']==notes
        outline=dock.settings()['outline']
        assert '**Journey' in outline and outline.count('## Group ')==len(w.render_groups())
        options=w.render_group_options['2']
        assert (options['blend'],options['blendSide'],options['blendLength'])==('perceptual_crossfade','source',22/24)
        assert blend_frame_halves(options['blendLength'],'source')==(11,11)
        ctx=w.capture_render_group()
        ctx.update(projectType='minimax_references',workspaceDefinition=w.workspace_definitions['minimax_references'])
        assert w.new_group_context(ctx)['workspaceDefinition']['engine']=='minimax_frames'
        shots=w.grouped_sequence.project_shots()
        assert shot_layout(shots,w.shot_sequence_settings)[1]==100*24
        assert [s.id for s in w.segments if s.id in {first.id,second.id}]==[first.id,second.id]
        assert all(s.prompt.startswith('Story') for s in w.segments)
        assert w.minimax_prompt_text and w.render_group_options['1']['context']['globalPrompt'].startswith('Story')
        assert any('previous_group' in rules and 'Story' in rules for _,rules in requests)
        writers=[rules for title,rules in requests if title=='narrative_group']
        assert '"incoming_continuity": "Story 3 ending_state"' in writers[1]
        assert '"start_frame": 0' in writers[0] and f'"end_frame": {round(first.duration*24)}' in writers[0]
        assert w.minimax_prompt_text.count('[Shot 1]')==1 and '00:59.000' not in w.minimax_prompt_text
        assert '"accents_s": [' in writers[0] and 'data:audio' not in writers[0]
        text_before=w.minimax_prompt_text
        dock.mode.setCurrentIndex(dock.mode.findData('reference'))
        music_requests = []
        def music_job(operation,args,ready,failed,**options):
            music_requests.append(args[0])
            ready(dict(path=str(score)))
        monkeypatch.setattr(w,'start_render_job',music_job)
        with patch.object(QInputDialog,'getMultiLineText',return_value=('End at dawn.',True)):
            dock.refine.menu().actions()[0].trigger()
        until(lambda: not w.ai_busy)
        assert 'End at dawn.' in requests[-1][1] and w.minimax_prompt_text!=text_before
        assert dock.settings()['outline']!=outline and dock.settings()['story']==notes
        until(lambda:any(c.lane==2 and c.name=='Narrative score' for c in w.audio_panel.clips))
        assert music_requests[0]['duration']==100 and 'music_caption' in music_requests[0]['prompt']
        saved=dock.settings()
        ids=[s.id for s in w.segments]
        archive=tmp_path/'story.ltxd'
        save_project_archive(archive,w.project_payload(False),w.segments)
        dock.score_remove.click()
        assert dock.score.value is None
        dock.picture_remove.click()
        assert dock.picture.value is None and Path(first.media_path).is_file()
        dock.story.clear()
        w.open_project(path=str(archive),display_name='Recovered story')
        until(lambda:w.current_project_name=='Recovered story')
        assert dock.settings()==saved
        assert ids==[s.id for s in w.segments] and w.minimax_prompt_text
    finally:
        w.close()

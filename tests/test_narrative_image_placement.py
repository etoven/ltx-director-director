import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from ltx_prompt_director import response_schemas
from ltx_prompt_director.models import Segment
from ltx_prompt_director.project_archive import save_project_archive


def test_narrative_writer_assigns_images_and_preserves_existing_media(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import QObject
    from ltx_prompt_director import narrative
    from ltx_prompt_director.narrative_editor import read_picture
    from ltx_prompt_director.narrative_panel import NarrativePanel
    import zipfile
    app=QApplication.instance() or QApplication([])
    def make(name,color):
        path=tmp_path/name;image=QImage(16,12,QImage.Format.Format_RGB32);image.fill(color);assert image.save(str(path));return path
    opening=make('opening.png',Qt.GlobalColor.blue);refs=[make('first.png',Qt.GlobalColor.red),make('second.png',Qt.GlobalColor.green)]
    prior=make('prior.png',Qt.GlobalColor.yellow)
    segments=[Segment('Opening','','','text','text','Opening',3),
              Segment('Middle','','','text','text','Middle',3,render_group=1),
              Segment('End','','','text','text','End',3,render_group=1),
              Segment('Prior',str(prior),str(prior),'image','start','Keep me',3,render_group=1)]
    definition=dict(engine='generic',prompt_mode='generic',generation_prompts={})
    def record(group,items):
        return dict(id=str(group),projectType='test',definition=definition,direction='',settings={},subjects=[],reference_slots=[],subject_state={},production='',
                    segments=[dict({k:getattr(s,k) for k in ('id','kind','name','role','prompt','image_prompt','artwork_prompt','duration','subtitle')},has_media=bool(s.media_path)) for s in items],
                    frames=sum(round(s.duration*24) for s in items),extra=0,overlap=0,locked=False,clip=False,**{'global':''})
    groups=[record(0,segments[:1]),record(1,segments[1:])]
    bundle=dict(story='A story',outline='',picture=read_picture(opening),images=[read_picture(p) for p in refs],score=None,mode='auto',runtime=0,groups=groups,template={})
    monkeypatch.setattr(narrative,'subjects',lambda *args:[])
    monkeypatch.setattr(narrative,'layout_for',lambda definition:'')
    monkeypatch.setattr(narrative,'render_workspace_prompt',lambda *args:'')
    monkeypatch.setattr(narrative,'request_outline',lambda provider,model,key,timeout,rules,outlines,images:{key:{'story':'Scene'} for key in outlines})
    calls=[]
    def request(provider,model,key,timeout,rules,contract,images=()):
        calls.append((contract,images))
        fields=contract['properties'];prompt_ids=fields['segments']['properties']
        result=dict(segments={ident:'Updated '+ident for ident in prompt_ids},production='Production',ending_state='End state',outline_markdown='Outline')
        if 'narrative_image_choices' in fields:
            eligible=list(fields['narrative_image_choices']['properties'])
            result['narrative_image_choices']={key:'image_'+str(i+1) for i,key in enumerate(eligible)}
        with response_schemas.using(contract):response_schemas.validate(json.dumps(result))
        return result
    monkeypatch.setattr(narrative,'request',request)
    result=narrative.write_narrative(bundle,'chatgpt','fixture','',10,False,'',tmp_path/'media')
    assert segments[3].id not in result['groups'][1]['media_assignments']
    assert len(result['groups'][1]['media_assignments'])==2
    assert all(sum(item.get('role')=='narrative reference' for item in images)==2 for _,images in calls)
    class Story(QObject):
        def update_outline(self,value):self.outline=value
    noop=lambda *args,**kwargs:None
    contexts={str(i):{'context':{'projectType':'test','workspaceDefinition':definition}} for i in (0,1)}
    owner=SimpleNamespace(workspace_engine='generic',segments=segments,render_group_options=contexts,prompt_template_states={},
        current_segment=lambda:segments[0],_active_render_group=0,unified_workspace=False,apply_render_group=noop,
        refresh_timeline=noop,refresh_shared_editor=noop,prompt_surface=SimpleNamespace(structured=SimpleNamespace(refresh=noop)),mark_dirty=noop)
    target=SimpleNamespace(owner=owner,authoring=lambda:owner.segments,mode_context=lambda context:context,
        story=Story(),status=SimpleNamespace(setText=noop),mode=SimpleNamespace(currentData=lambda:'auto'))
    NarrativePanel.apply(target,result,{'projectType':'test','workspaceDefinition':definition})
    assert Path(segments[0].media_path).read_bytes()==opening.read_bytes()
    assert Path(segments[1].media_path).read_bytes()==refs[0].read_bytes()
    assert Path(segments[2].media_path).read_bytes()==refs[1].read_bytes()
    assert segments[3].media_path==str(prior) and segments[3].prompt.startswith('Updated')
    archive=tmp_path/'project.ltxd';payload={'frames':[s.to_dict() for s in segments],'projectNarrative':{'images':bundle['images']}}
    save_project_archive(archive,payload,segments)
    with zipfile.ZipFile(archive) as saved:
        manifest=json.loads(saved.read('project.json'))
        assert [saved.read(row['archiveSource']) for row in manifest['frames']]==[opening.read_bytes(),refs[0].read_bytes(),refs[1].read_bytes(),prior.read_bytes()]
        assert len(manifest['projectNarrative']['images'])==2

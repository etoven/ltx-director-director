"""Qt Widgets menu presentation for the authored timeline."""
from .menu_strings import MENU_TEXT, DYNAMIC, SPLITS, BLENDS, SIDES, TRACK, STRIP
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QActionGroup, QColor, QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QMenu

from .blend_timing import FPS
from .models import split_segment, split_segment_parts
from .shot_sequence import MODES
from .timeline_commands import segment_offset
from .timeline_keys import hint
from .timeline_split import position, split_group
from .timeline_strings import COMMANDS, MENUS, SPLIT_HINT


def group_actions(menu, owner, group, ident=None):
    point = position(owner, group, ident)
    split = menu.addAction(COMMANDS['group'][0], lambda: split_group(owner, group, ident))
    hint(split, owner, 'group').setEnabled(bool(point))
    split.setToolTip(SPLIT_HINT)
    add = menu.addAction(COMMANDS['insert'][0], lambda: owner.timeline_groups.insert_empty_after(group, ident))
    hint(add, owner, 'insert')


def show_segment_menu(owner, point) -> None:
    menu = segment_menu(owner, point)
    if menu:
        menu.exec(owner.timeline.viewport().mapToGlobal(point))
        menu.deleteLater()


def segment_menu(owner, point):
    if owner.ai_busy:
        return
    item = owner.timeline.itemAt(point)
    if not item:
        return
    owner.timeline.setCurrentItem(item)
    segment = owner.current_segment()
    menu = QMenu(owner)
    menu.setProperty("directorScope", "Segment")
    menu.setToolTipsVisible(True)
    if segment and owner.linked_group(segment.render_group):
        link = owner.linked_group(segment.render_group)
        menu.addAction(MENU_TEXT['segment_open_linked_source_project'], lambda: owner.open_library_project(project_id=link["id"], reveal=True))
        return menu
    if segment:
        rect = owner.timeline.visualItemRect(item)
        offset = segment.duration * (point.x() - rect.left()) / max(1, rect.width())
        playhead = segment_offset(owner, segment)
        at_head = menu.addAction(MENU_TEXT['segment_split_segment_at_playhead'], lambda: owner.split_timeline_segment(segment.id, playhead))
        hint(at_head, owner, 'split').setEnabled(0 < playhead < segment.duration)
        if segment.kind == "image":
            from .segment_crop import add_crop_action
            hint(add_crop_action(menu, owner, segment), owner, 'crop')
            if segment.original_image():
                from .image_upscale_ui import restore_original
                restore = menu.addAction(MENU_TEXT['segment_restore_original_image'])
                restore.setToolTip('Restore the full image saved before editing this segment. Undo with Ctrl+Z.')
                restore.setEnabled(segment.artwork_status != 'generating')
                restore.triggered.connect(lambda checked=False: restore_original(owner, segment))
        if owner.workspace_engine.startswith('minimax') or owner.video_extensions:
            group_actions(menu, owner, segment.render_group)
        split_menu = menu.addMenu(MENU_TEXT['segment_more_split_options'])
        split_action = split_menu.addAction(MENU_TEXT['segment_at_clicked_position'])
        split_action.setToolTip("Divide this segment at the clicked position; keep its media and prompt on both sides.")
        try:
            split_segment(segment, offset, FPS)
            can_split = True
        except ValueError:
            can_split = False
        if getattr(owner, "timeline_review_pending", set()):
            can_split = False
            split_action.setToolTip("Approve or deny pending timeline edits before splitting.")
        if segment.artwork_status == "generating":
            can_split = False
            split_action.setToolTip("Wait for this segment's artwork to finish before splitting.")
        can_split = can_split and owner.timeline_count_allowed(len(owner.segments) + 1, report=False)
        split_action.setEnabled(can_split)
        split_action.triggered.connect(
            lambda checked=False, sid=segment.id, at=offset: owner.split_timeline_segment(sid, at))
        for count in (2, 3):
            choices = split_menu.addMenu(DYNAMIC['split'].format(count=count))
            try:
                split_segment_parts(segment, count, FPS)
                available = (not getattr(owner, "timeline_review_pending", set())
                             and segment.artwork_status != "generating"
                             and owner.timeline_count_allowed(len(owner.segments) + count - 1, report=False))
            except ValueError:
                available = False
            choices.setEnabled(available)
            for title, style, tip in (
                (SPLITS["keep"], "keep", "Equal parts with the same prompt and consecutive source intervals."),
                (SPLITS["divide"], "divide", "Distribute the written action beats across equal parts; review before keeping the result."),
                (SPLITS["cuts"], "cuts", "Split action beats into separate shots, with hard cuts to close-ups; review the result."),
            ):
                action = choices.addAction(title)
                action.setToolTip(tip)
                action.setEnabled(available and (style == "keep" or bool(segment.prompt.strip())))
                action.triggered.connect(
                    lambda checked=False, sid=segment.id, n=count, mode=style:
                    owner.split_timeline_segment_parts(sid, n, mode))
        menu.addSeparator()
    if segment:
        artwork = menu.addMenu(MENU_TEXT['segment_artwork'])
        artwork_generate = artwork.addAction(MENU_TEXT['segment_generate_artwork'])
        artwork_generate.setToolTip(
            "Create artwork from this segment's prompt using neighboring references; "
            "existing image segments are edited using their own original image.")
        artwork_generate.setEnabled(
            segment.kind in {"text", "image"}
            and segment.artwork_status != "generating")
        artwork_generate.triggered.connect(
            lambda checked=False, sid=segment.id: owner.generate_artwork_for_segment(sid))
        if segment.kind == 'image':
            from .image_upscale_ui import edit as edit_image
            from .menu_strings import EDIT_MODELS
            for family, label in EDIT_MODELS.items():
                edit_action = artwork.addAction(label)
                edit_action.setEnabled(segment.artwork_status != 'generating')
                edit_action.triggered.connect(
                    lambda checked=False, sid=segment.id, model=family: edit_image(owner, sid, model))
        menu.addSeparator()
    if segment and segment.artwork_prompt and segment.artwork_status in {"awaiting", "failed"}:
        artwork_action = artwork.addAction(
            MENU_TEXT['segment_render_requested_artwork'] if segment.artwork_status == "awaiting"
            else MENU_TEXT['segment_retry_artwork_generation'], owner.retry_selected_artwork
        )
        artwork_action.setToolTip("Use your configured image-generation model and API key")
        menu.addSeparator()
    if segment and segment.kind == "text":
        if not owner.unified_workspace:
            menu.addAction(MENU_TEXT['segment_edit_text_prompt'], owner.focus_segment_prompt)
        menu.addAction(MENU_TEXT['segment_convert_to_image_segment'], owner.convert_text_segment_to_image)
    else:
        if segment:
            convert = menu.addAction(MENU_TEXT['segment_convert_to_text_segment'])
            convert.setToolTip("Keep this segment's prompt and timing as an editable text beat.")
            convert.setEnabled(not getattr(owner, "timeline_review_pending", set())
                               and segment.artwork_status != "generating")
            convert.triggered.connect(owner.convert_selected_segment_to_text)
        menu.addAction(MENU_TEXT['segment_replace_media'], owner.replace_selected)
        if segment and segment.kind == "image":
            from .image_upscale_ui import start as start_upscale
            upscale = artwork.addMenu(MENU_TEXT['segment_upscale_image_with_ai'])
            upscale.setToolTip('Real-ESRGAN · keeps the original · configure in Settings → Local models → Image upscaler')
            for scale in (2,4):
                upscale.addAction(DYNAMIC['upscale'].format(scale=scale),lambda checked=False,sid=segment.id,n=scale:start_upscale(owner,sid,n))
            menu.addAction(MENU_TEXT['segment_copy_image'], owner.copy_selected_image)
            paste_action = menu.addAction(MENU_TEXT['segment_paste_image_to_replace'], owner.paste_image_to_replace)
            clipboard_data = QApplication.clipboard().mimeData()
            paste_action.setEnabled(clipboard_data is not None and clipboard_data.hasImage())
        if segment and segment.kind == 'image':
            from .image_upscale_ui import export_version
            export = menu.addMenu(MENU_TEXT['segment_export_image'])
            export.addAction(MENU_TEXT['segment_original'],lambda checked=False,sid=segment.id:export_version(owner,sid,True))
            enhanced = export.addAction(MENU_TEXT['segment_upscaled'],lambda checked=False,sid=segment.id:export_version(owner,sid,False))
            enhanced.setEnabled(bool(segment.upscale_original_path))
        else:
            menu.addAction(MENU_TEXT['segment_export_video'], owner.export_selected_segment)
        menu.addAction(MENU_TEXT['segment_set_as_start_frame'], lambda: owner.set_role("start"))
        menu.addAction(MENU_TEXT['segment_set_as_end_frame'], lambda: owner.set_role("end"))
    menu.addSeparator()
    project = menu.addMenu(MENU_TEXT['segment_project'])
    project.addActions(owner.project_history.edit_actions)
    owner.add_project_save_actions(project)
    menu.addSeparator()
    hint(menu.addAction(MENU_TEXT['segment_delete_segment'], owner.delete_selected), owner, "delete")
    return menu


def rename_group(owner, group):
    from PySide6.QtWidgets import QInputDialog
    old = owner.render_group_options.get(str(group), {}).get('groupName', '')
    scope = owner.current_project_id, owner.workspace_revision
    name, ok = QInputDialog.getText(owner, 'Rename group', 'Group name (leave blank for automatic numbering)', text=old)
    if not ok or scope != (owner.current_project_id, owner.workspace_revision) or group not in owner.render_groups():
        return
    name = name.strip()
    if name != old:
        options = owner.render_group_options.setdefault(str(group), {})
        if name:
            options['groupName'] = name
        else:
            options.pop('groupName', None)
        owner.mark_dirty()
        owner.extension_brackets.update()
        owner.update_render_controls()


def group_menu(header, group, *, focus=True):
    actions = header.owner.timeline_groups
    if focus:
        header.setFocus()
    menu = QMenu(header)
    menu.setProperty("directorScope", "Group")
    menu.setToolTipsVisible(True)
    from .panel_design import add_status_menu
    project_id = header.owner.current_project_id
    menu.addAction(MENU_TEXT['group_rename'], lambda: rename_group(header.owner, group))
    group_actions(menu, header.owner, group)
    render = menu.addMenu(MENUS['render'])
    for label, priority in [('Queue Group', 'queue'), ('Render Next', 'next'), ('Render Now', 'now')]:
        render.addAction(label, lambda checked=False, order=priority: header.owner.queue_timeline_group(group, order))
    export = menu.addMenu(MENUS['export'])
    export.addAction(MENUS['group_export'], lambda: actions.export_group(group))
    video = header.attached_video(group)
    from .revision_ui import browse, named_backup
    menu.addSeparator()
    find = menu.addAction(MENU_TEXT['group_find_source_project_from_output_video'], lambda: browse(header.owner, group, video))
    find.setEnabled(bool(video))
    menu.addAction(MENU_TEXT['group_save_backup'], lambda: named_backup(header.owner))
    restore = menu.addAction(MENU_TEXT['group_restore_backup'], lambda: browse(header.owner, group))
    restore.setEnabled(bool(header.owner.current_project_id))
    if video:
        source = Path(video)
        export.addAction(MENU_TEXT['group_download_attached_video'], lambda: header.owner.download_video_file(source, source.name))
    menu.addSeparator()
    add_status_menu(menu, MENUS['status'], header.owner.project_status_tags(),
                    header.owner.timeline_group_status(project_id, group),
                    lambda name: header.owner.set_timeline_group_status(project_id, group, name))
    menu.addAction(MENUS['replace'], lambda: actions.replace_group(group))
    menu.addAction(MENU_TEXT['group_make_group_its_own_project'], lambda: actions.extract(group))
    links = menu.addMenu(MENUS['links'])
    link = header.owner.render_group_options.get(str(group), {}).get('projectLink')
    if link:
        links.addAction(MENU_TEXT['group_open_linked_source_project'], lambda: header.owner.open_library_project(project_id=link['id'], reveal=True))
    links.addAction(MENU_TEXT['group_replace_with_linked_project'], lambda: actions.choose_link(group))
    links.addAction(MENU_TEXT['group_add_linked_project_group'], lambda: actions.choose_link())
    header.owner.add_project_save_actions(menu.addMenu(MENUS['project']))
    menu.addSeparator()
    menu.addAction(MENU_TEXT['group_delete_entire_group'], lambda: actions.delete(group))
    return menu


def shot_menu(timeline, owner, index):
    ids=[item.data(Qt.ItemDataRole.UserRole) for item in timeline.selectedItems()]
    menu=QMenu(timeline);menu.setToolTipsVisible(True)
    ident=timeline.item(index).data(Qt.ItemDataRole.UserRole)
    clip=timeline.clips[index]
    frame=round((timeline.playhead-clip['start'])*FPS)
    split=menu.addAction(MENU_TEXT['shottimeline_split_at_playhead'],lambda:timeline.split_requested.emit(ident,frame))
    hint(split, owner, 'split').setEnabled(not clip.get('linked') and 0<frame<clip['source_end']-clip['source_start'])
    engine = getattr(getattr(timeline, 'source_owner', None) or owner, 'workspace_engine', '')
    crop_owner = getattr(timeline, 'source_owner', None) or owner
    if timeline._shots[index].media_path and hasattr(crop_owner,'shot_sequence_panel'):
        from .sequence_crop import icon, open_crop
        crop = menu.addAction(icon(1), MENU_TEXT['shottimeline_crop_video'], lambda: open_crop(crop_owner, ident))
        hint(crop, crop_owner, 'crop').setEnabled(not clip.get('linked'))
        menu.addAction(icon(1), MENU_TEXT['shottimeline_crop_sequence_track'], lambda: open_crop(crop_owner))
    if engine == 'shot_sequence' and timeline._shots[index].media_path:
        detect = menu.addAction(MENU_TEXT['shottimeline_split_into_groups_by_shot'], lambda: timeline.detect_requested.emit(ident))
        detect.setEnabled(not clip.get('linked') and clip['source_end']-clip['source_start'] > 1)
        detect.setToolTip('Detect cuts in the trimmed clip and create one group per shot.')
    if hasattr(owner, 'timeline_groups'):
        project_group = timeline._shots[index].render_group
        group_actions(menu, owner, project_group, ident)
        menu.addAction(MENUS['replace'], lambda: owner.timeline_groups.replace_group(project_group))
    menu.addSeparator()
    blend_menu=menu.addMenu(MENUS['blend']);blend_menu.addSection(MENU_TEXT['shottimeline_side'])
    sides={timeline._options.get('shot_transitions',{}).get(ident,{}).get('side',timeline._options['side']) for ident in ids}
    group=QActionGroup(menu);group.setExclusive(True)
    for side,label in SIDES.items():
        action=blend_menu.addAction(label);action.setCheckable(True)
        action.setChecked(sides=={side});group.addAction(action)
        action.triggered.connect(lambda checked=False,side=side:timeline.side_requested.emit(ids,side))
    blend_menu.addSection(MENU_TEXT['shottimeline_blend_mode'])
    blends={timeline._options.get('shot_transitions',{}).get(ident,{}).get('blend',timeline._options['blend']) for ident in ids}
    group=QActionGroup(menu);group.setExclusive(True)
    labels=BLENDS
    for mode in MODES:
        action=blend_menu.addAction(labels.get(mode,mode.replace('_',' ').title()));action.setCheckable(True)
        action.setChecked(blends=={mode});group.addAction(action)
        action.triggered.connect(lambda checked=False,mode=mode:timeline.blend_requested.emit(ids,mode))
    selected={timeline.statuses.get(ident,'').casefold() for ident in ids}
    status_menu=menu.addMenu(MENUS['status'])
    group=QActionGroup(menu);group.setExclusive(True)
    for name,color in [('',None)]+[(t['name'],t['color']) for t in timeline.status_tags]:
        action=status_menu.addAction(name or 'No status');action.setCheckable(True)
        action.setChecked(selected=={name.casefold()});group.addAction(action)
        if color:
            swatch=QPixmap(16,16);swatch.fill(QColor(color));action.setIcon(QIcon(swatch))
        action.triggered.connect(lambda checked=False,name=name:timeline.status_requested.emit(ids,name))
    exports = menu.addMenu(MENUS['export'])
    if hasattr(owner, 'timeline_groups'):
        exports.addAction(MENUS['group_export'], lambda: owner.timeline_groups.export_group(project_group))
    export=exports.addAction(MENU_TEXT['shottimeline_export_segment_video'],lambda:timeline.export_requested.emit(ident))
    from .local_sequence_crop import crop_for
    if crop_for(timeline._options,ident):
        export.setToolTip('Export this strip with its crop at the project resolution.')
        exports.addAction(MENU_TEXT['shottimeline_export_original_segment'], lambda: crop_owner.export_segment(timeline._shots[index],index+1))
    else:
        export.setToolTip('Export the trimmed source with original video/audio codecs. Stream-copy cuts depend on source keyframes.')
    menu.addSeparator()
    delete = menu.addAction(MENU_TEXT['shottimeline_delete'], timeline.remove_requested.emit)
    hint(delete, owner, 'delete')
    delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
    delete.setShortcutVisibleInContextMenu(True)
    delete.setToolTip('Delete shot (' + delete.shortcut().toString() + ')')
    return menu


def audio_menu(canvas, clip, clips):
    panel = canvas.panel
    menu = QMenu(canvas)
    if clip and not panel.linked_clip(clip):
        menu.addAction(MENU_TEXT['audiocanvas_audio_properties']).setData('properties')
        for field, label in STRIP:
            action = menu.addAction(label)
            hint(action, panel.owner, field)
            action.setData(field)
            action.setCheckable(True)
            action.setChecked(getattr(clip, field))
        if not hasattr(clip, '_source_shot_id'):
            menu.addAction(MENU_TEXT['audiocanvas_duplicate_strip']).setData('duplicate')
            hint(menu.addAction(MENU_TEXT['audiocanvas_remove_strip']), panel.owner, 'delete').setData('remove')
        menu.addSeparator()
    if clips:
        if not clip:
            menu.addAction(MENU_TEXT['audiocanvas_track_properties']).setData('track')
        for field, label in TRACK:
            action = menu.addAction(label)
            action.setData('track_' + field)
            action.setCheckable(True)
            action.setChecked(any(getattr(c, field) for c in clips))
    menu.addAction(MENU_TEXT['audiocanvas_add_audio']).setData('add')
    return menu

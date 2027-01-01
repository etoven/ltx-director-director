"""MiniMax preview choices. Only the default applies to future queue entries."""
from PySide6.QtWidgets import QHBoxLayout, QPushButton
from .local_generation import load_profile, save_profile


def add_preview_controls(panel, settings):
    layout = panel.controls.layout()
    layout.removeWidget(panel.job_name)
    row = QHBoxLayout()
    row.addWidget(panel.job_name, 1)
    button = QPushButton('TinyVAE')
    button.setCheckable(True)
    button.setStyleSheet('QPushButton:checked{background:#12678c;border:1px solid #41d9fb;color:white;border-radius:5px}')
    button.setToolTip('Use TinyVAE previews for new MiniMax jobs. Download it on the render host in Local models → Video · H3.')
    button.setChecked(bool(load_profile(settings).get('video_preview_tiny')))
    row.addWidget(button)
    layout.insertLayout(0, row)

    def set_default(enabled):
        save_profile(settings, dict(load_profile(settings), video_preview_tiny=enabled))

    button.clicked.connect(set_default)
    panel.list.tiny_requested.connect(lambda job: toggle_preview(panel, job))


def can_toggle(job):
    return (not job.portable.get('remote_resume_only') and
            (job.state == 'Waiting' or
             (job.state == 'Rendering' and job.source == 'local' and job.portable.get('input_bundle'))))


def toggle_preview(panel, job):
    if not can_toggle(job):
        return
    enabled = not job.portable.get('tiny_preview', False)
    job.portable['tiny_preview'] = enabled
    panel.queue.changed.emit()
    if job.state != 'Rendering':
        return
    from .video_job_bundle import job_directory
    run = getattr(job, 'preview_run', '')
    if not run:
        return
    def publish():
        path = job_directory(job.id) / ('tiny-preview-' + run)
        temporary = path.with_suffix('.tmp')
        temporary.write_bytes(b'1' if enabled else b'0')
        temporary.replace(path)
    def failed(message):
        if job.portable.get('tiny_preview') == enabled:
            job.portable['tiny_preview'] = not enabled
            panel.queue.changed.emit()
        panel.file_status.setText('Could not change TinyVAE preview. ' + message)
        panel.file_status.show()
    panel.owner.start_disk_job(publish, (), lambda _: None, failed, serialized=True, activity=False)

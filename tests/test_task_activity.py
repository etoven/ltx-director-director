import threading
import time

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from ltx_prompt_director.task_progress import report_progress
from test_workspace_chrome import APP, make_window


def test_status_bar_shows_disk_progress_and_render_queue(tmp_path):
    window = make_window()
    activity = window.task_activity
    release = threading.Event()
    errors = []

    def wait_for(predicate):
        deadline = time.monotonic() + 4
        while not predicate() and time.monotonic() < deadline:
            APP.processEvents()
            time.sleep(.01)
        assert predicate()

    def export(target):
        report_progress(43, "Packing original media")
        if not release.wait(6):
            raise RuntimeError("Test export timed out")
        target.write_bytes(b"exported")

    try:
        target = tmp_path / "Scene.tar"
        window._reserved_exports.add(str(target))
        window.start_disk_job(export, (target,), lambda _: None, errors.append)
        window.render_queue.set_paused(True)
        window.render_queue.enqueue(lambda: None, (), lambda _: None, errors.append, title="Cloud image")
        wait_for(lambda: "43%" in activity.text())
        assert activity.animation.isActive()
        QTest.mouseClick(activity, Qt.MouseButton.LeftButton)
        assert activity.popup.isVisible()
        rows = {activity.tree.topLevelItem(i).text(0): activity.tree.topLevelItem(i)
                for i in range(activity.tree.topLevelItemCount())}
        assert rows["Export · Scene.tar"].text(1) == "43%"
        assert rows["Export · Scene.tar"].text(2) == "Packing original media"
        assert rows["Render · Cloud image"].text(1) == "Waiting"
        release.set()
        wait_for(target.is_file)
        wait_for(lambda: activity.tree.topLevelItemCount() == 1)
        assert activity.tree.topLevelItem(0).text(0) == "Render · Cloud image"
        assert target.read_bytes() == b"exported"
        assert not errors
    finally:
        release.set()
        activity.popup.hide()
        window.close()

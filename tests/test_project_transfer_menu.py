import json
import tarfile
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image
from PySide6.QtCore import QPoint, QTimer, Qt
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMenu

from ltx_prompt_director import ui
from ltx_prompt_director.media import data_url
from ltx_prompt_director.models import Segment
from ltx_prompt_director.project_archive import read_project, save_project_archive
from test_workspace_chrome import APP, make_window


def test_project_context_menus_round_trip_and_merge_nested_collection(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    exports = tmp_path / "exports"
    image = tmp_path / "source.png"
    Image.new("RGB", (24, 32), "navy").save(image)
    artwork = image.read_bytes()
    cover = data_url(str(image))
    workflow = tmp_path / "workflow.json"
    workflow.write_text('{"fixture": true}', encoding="utf-8")
    audio = tmp_path / "voice.wav"
    audio.write_bytes(b"RIFF\x00\x00\x00\x00WAVE sound fixture")
    review = tmp_path / "review.webm"
    review.write_bytes(b"review video fixture")
    segment = Segment(image.name, str(image), str(image), prompt="An editable beat")
    nested = "Scene" + ui.COLLECTION_SEPARATOR + "Alternates"

    for ident, collection in (("solo", ""), ("take", nested)):
        path = root / f"{ident}.LTXD"
        payload = {
            "app": "ltx-director-director", "projectType": "ltx",
            "frames": [segment.to_dict()], "globalPrompt": "Saved direction",
            "conditioningAudio": {"clips": [{"name": audio.name, "media_path": str(audio)}]},
            "minimaxH3": {"referenceImages": [{"name": "Reference.png", "image": cover}]},
        }
        save_project_archive(path, payload, [segment])
        record = {
            "id": ident, "name": ident.title(), "collection": collection, "projectType": "ltx",
            "description": "For review", "projectPath": str(path), "thumbnailData": cover,
            "projectFiles": [{"name": workflow.name, "path": str(workflow)},
                             {"name": "Missing script.json", "path": str(tmp_path / "missing.json")}],
            "previewVideoName": review.name, "previewVideoPath": str(review),
            "groupAttachments": {"7": {"clip": {"path": str(review), "preview_path": str(image)}, "revision": 3}},
        }
        (root / f"{ident}.meta.json").write_text(json.dumps(record), encoding="utf-8")
    original = (root / "take.LTXD").read_bytes()

    with patch.object(ui, "project_library_path", return_value=root), patch.object(ui.QMessageBox, "critical") as errors:
        window = make_window()
        try:
            window.settings.setValue("segment_export_dir", str(exports))
            window.project_dock.show()
            window.library_surface.clear_filters()
            QTest.qWait(40)
            view = window.project_list

            def tile(name):
                return next(view.item(index) for index in range(view.count())
                            if view.item(index).data(Qt.ItemDataRole.UserRole)["name"] == name)

            def choose_action(point, label):
                clicked = []

                def click():
                    popup = APP.activePopupWidget()
                    if isinstance(popup, QMenu):
                        action = next((action for action in popup.actions() if action.text() == label), None)
                        if action is not None:
                            clicked.append(action.text())
                            QTest.mouseClick(popup, Qt.MouseButton.LeftButton, pos=popup.actionGeometry(action).center())
                        popup.close()

                QTimer.singleShot(25, click)
                APP.sendEvent(view.viewport(), QContextMenuEvent(
                    QContextMenuEvent.Reason.Mouse, point, view.viewport().mapToGlobal(point),
                ))
                assert clicked == [label]
                for _ in range(250):
                    if not window._pending_disk_jobs:
                        break
                    APP.processEvents()
                    time.sleep(0.02)
                assert not window._pending_disk_jobs
                errors.assert_not_called()

            def import_files(*paths):
                point = QPoint(5, view.viewport().height() - 5)
                assert view.itemAt(point) is None
                with patch.object(ui, "choose_files", return_value=[str(path) for path in paths]) as picker:
                    choose_action(point, "Import Projects…")
                    assert picker.call_args.kwargs["multiple"]
                    filters = picker.call_args.args[-1].split(";;")
                    assert [entry.partition(" (")[0] for entry in filters] == [
                        "All Director Imports", "Director Projects", "Project Bundles",
                    ]

            choose_action(view.visualItemRect(tile("Solo")).center(), "Export Project")
            single = exports / "Solo.LTXD"
            assert zipfile.is_zipfile(single)
            window.settings.setValue(f"project_custom_order/{nested}", '["project:take"]')
            choose_action(view.visualItemRect(tile("Scene")).center(), "Export Collection")
            bundle = exports / "Scene.tar"
            with tarfile.open(bundle) as archive:
                assert any(item.name.endswith("-Take.LTXD") for item in archive.getmembers())

            plain_bundle = tmp_path / "standalone.tar.gz"
            with tarfile.open(plain_bundle, "w:gz") as archive:
                archive.add(root / "solo.LTXD", arcname="Standalone.LTXD")
            import_files(single, bundle, plain_bundle)
            records = window.library_records()
            imported_solo = next(record for record in records if record["name"] == "Solo" and record["id"] != "solo")
            imported_take = next(record for record in records if record["name"] == "Take" and record["id"] != "take")
            assert imported_solo["collection"] == ""
            assert imported_take["collection"] == nested
            tile("Solo").setSelected(True)
            tile("Standalone").setSelected(True)
            choose_action(view.visualItemRect(tile("Standalone")).center(), "Export Selected Projects")
            with tarfile.open(exports / "Selected_Projects.tar") as archive:
                assert sum(entry.name.endswith(".LTXD") for entry in archive.getmembers()) == 2
            assert window.custom_project_order(f"project_custom_order/{nested}") == [
                "project:take", f"project:{imported_take['id']}",
            ]
            assert (root / "take.LTXD").read_bytes() == original
            assert imported_take["description"] == "For review"
            assert imported_take["thumbnailData"] == cover
            assert Path(imported_take["projectFiles"][0]["path"]).read_bytes() == workflow.read_bytes()
            assert json.loads(Path(imported_take["projectFiles"][1]["path"]).read_bytes())["missing"]
            assert Path(imported_take["previewVideoPath"]).read_bytes() == review.read_bytes()
            image.unlink()
            payload = read_project(imported_take["projectPath"])
            assert payload["globalPrompt"] == "Saved direction"
            assert payload["frames"][0]["prompt"] == "An editable beat"
            assert payload["minimaxH3"]["referenceImages"][0]["image"] == cover
            assert Path(payload["conditioningAudio"]["clips"][0]["media_path"]).read_bytes() == audio.read_bytes()
            group = payload["renderGroupOptions"]["7"]
            assert group["attachmentRevision"] == 3
            assert Path(group["clip"]["path"]).read_bytes() == review.read_bytes()
            assert Path(group["clip"]["preview_path"]).read_bytes() == artwork
            with zipfile.ZipFile(imported_take["projectPath"]) as archive:
                assert archive.read(payload["frames"][0]["archiveSource"]) == artwork
        finally:
            window.close()

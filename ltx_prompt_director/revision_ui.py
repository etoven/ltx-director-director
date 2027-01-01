"""Project recovery and shared revision calendar."""

from .director_controls import ActionButton, DirectorButtonBox
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, QSize, QDate
from PySide6.QtGui import QColor, QFont, QIcon, QPixmap, QTextCharFormat, QImage
from PySide6.QtWidgets import (
    QCalendarWidget,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
)

from .revision_store import folder_for, read, reconstruct, records, database
from .revision_video import attach, fingerprint, embedded, movie_project


def named_backup(owner):
    scope = owner.current_project_id, owner.workspace_revision
    title, ok = QInputDialog.getText(owner, "Save Backup", "Backup name")
    if ok and scope == (owner.current_project_id, owner.workspace_revision):
        owner.save_library_project(automatic=True, backup_title=title.strip() or "Manual backup")


def thumbnail(path):
    import av

    try:
        with av.open(str(path), options={"protocol_whitelist": "file"}) as stream:
            image = next(stream.decode(video=0)).to_image()
            image.thumbnail((128, 80))
            data = image.convert("RGB").tobytes()
            return QImage(
                data, image.width, image.height, image.width * 3, QImage.Format.Format_RGB888
            ).copy()
    except (OSError, ValueError, StopIteration):
        return QImage()


class Calendar(QDialog):
    def __init__(self, owner, rows, search=False, target="selected group"):
        super().__init__(owner)
        self.setWindowTitle("Find Source Project" if search else "Restore Group Backup")
        self.resize(840, 410)
        self.owner = owner
        self.rows = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.addWidget(QLabel(f"Only {target} will be replaced. Director will save a backup first."))
        body = QHBoxLayout()
        layout.addLayout(body)
        self.calendar = QCalendarWidget()
        self.calendar.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        header = QTextCharFormat()
        header.setBackground(QColor("#292e39"))
        header.setForeground(QColor("#e3eaf4"))
        self.calendar.setHeaderTextFormat(header)
        self.calendar.setMinimumWidth(310)
        body.addWidget(self.calendar, 4)
        self.list = QListWidget()
        self.list.setMinimumWidth(380)
        self.list.setIconSize(QSize(96, 60))
        body.addWidget(self.list, 6)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor("#24acbe"))
        fmt.setFontWeight(QFont.Weight.Bold)
        for row in rows:
            when = datetime.fromisoformat(row["date"]).astimezone()
            day = QDate(when.year, when.month, when.day)
            self.calendar.setDateTextFormat(day, fmt)
            self.rows.setdefault(day, []).append((when, row))
        self.calendar.setSelectedDate(max(self.rows))
        self.buttons = DirectorButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.restore = ActionButton("Restore Group", role="primary")
        self.buttons.addButton(self.restore, QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.calendar.selectionChanged.connect(self.refresh)
        self.list.itemDoubleClicked.connect(self.accept)
        self.refresh()

    def refresh(self):
        self.list.clear()
        date = self.calendar.selectedDate()
        for when, row in sorted(self.rows.get(date, []), key=lambda pair: pair[0], reverse=True):
            label = row.get("projectName", "")
            if row.get("group") is not None:
                label += " · " + str(row.get("groupName") or f"Group {int(row['group']) + 1}")
            item = QListWidgetItem(f"{when:%H:%M:%S}  {row['title']}\n{label}")
            item.setSizeHint(QSize(340, 68))
            item.setToolTip(row["revisionGuid"])
            item.setData(Qt.ItemDataRole.UserRole, row)
            self.list.addItem(item)
            path = (row.get("output") or {}).get("path")
            if path:

                def show(image, item=item, day=date):
                    if self.isVisible() and self.calendar.selectedDate() == day and not image.isNull():
                        from shiboken6 import isValid

                        if isValid(item):
                            item.setIcon(QIcon(QPixmap.fromImage(image)))

                self.owner.start_disk_job(thumbnail, (path,), show, lambda _: None, activity=False)
        self.restore.setEnabled(bool(self.list.count()))
        self.list.setCurrentRow(0)


def matches(root, key, video, peers):
    from .revision_assets import project_root
    results = []
    imports = {}
    if video:
        token = fingerprint(video, root)
        from .revision_migration import refresh_index

        refresh_index(root)
        with database(root) as db:
            found = list(
                db.execute(
                    "SELECT run,path FROM videos WHERE quick=? AND full=?", (token["quick"], token["sha256"])
                )
            )
        paths = []
        for run, path in found:
            if Path(path).is_file() and fingerprint(path, Path(run))["sha256"] != token["sha256"]:
                continue
            paths.append(Path(run) / "Revision.json")
    else:
        from .group_storage import catalog
        folder = folder_for(root,key)
        paths = records(folder).values()
        imports = catalog(folder).get('imports',{})
    for path in set(paths):
        row = read(path)
        if not row or row["kind"] in ("submission","details"):
            continue
        original = imports.get(row.get('projectGuid'))
        if original:
            mapping = original['mapping']
            if row.get('group') is not None:
                source = str(row['group'])
                if source not in mapping:
                    continue
                row.update(sourceGroup=source,group=mapping[source])
            elif mapping:
                row['sourceGroups'] = {v:k for k,v in mapping.items() if list(mapping.values()).count(v)==1}
        row.pop("changes", None)
        from .revision_assets import project_root
        folder = project_root(path)
        if folder is None:
            continue
        if video and not row.get("output"):
            hit = next((v for v in row.get("outputs", []) if v["sha256"] == token["sha256"]), None)
            if hit:
                row.update(group=hit.get("group"), output=hit)
        if row.get('output'):
            from .group_storage import resolve
            row['output']['path']=str(resolve(folder,row['output']['path']))
        row.update(folder=str(folder), projectName=original['name'] if original else folder.name[:-35])
        results.append(row)
    if video:
        from .revision_network import remote_matches
        from .revision_migration import unindexed_matches
        from .local_generation import data_root

        data = data_root()
        network = root / "Network"
        if network.exists():
            with database(network) as db:
                for run, source in db.execute(
                    "SELECT run,path FROM videos WHERE quick=? AND full=?", (token["quick"], token["sha256"])
                ):
                    run = Path(run)
                    row = read(run / "Revision.json")
                    if (
                        row
                        and Path(source).is_file()
                        and fingerprint(source, run)["sha256"] == token["sha256"]
                    ):
                        row.pop("changes", None)
                        row.update(folder=str(project_root(run)), projectName="Network render")
                        results.append(row)
        if not results:
            results.extend(unindexed_matches(data, token))
        results.extend(remote_matches(peers, token, video))
        if (data := embedded(video)) and not any(
            row.get("revisionGuid") == data["revisionGuid"] and row.get("kind") == "render"
            for row in results
        ):
            results.append(
                dict(
                    title="Embedded video project",
                    date=datetime.fromtimestamp(Path(video).stat().st_mtime).astimezone().isoformat(),
                    revisionGuid=data["revisionGuid"],
                    group=data.get("group"),
                    output={"path": video},
                )
            )
    return results


def load_revision(row, video, target):
    from .project_archive import project_segments, project_audio_clips, prepare_referenced_project

    direct = False
    if "legacy" in row:
        from .project_archive import read_project

        value = read_project(row["legacy"])
    elif "folder" in row:
        from .project_paths import resolve_saved
        folder = Path(resolve_saved(row["folder"]))
        if row.get('groupHash') and not video:
            from .group_checkpoints import load_group
            value = load_group(records(folder)[row['backupGuid']].parent,row)
            direct = True
        else:
            value = reconstruct(folder,row['backupGuid'])
        if folder.parent.name in ("Network","network-projects"):
            run = records(folder)[row["backupGuid"]].parent
            for mapping in [*run.glob("Jobs/*/AssetMap.json"),*run.glob("AssetMap.json")]:
                paths = {p: str(folder / "Assets" / name) for p, name in read(mapping, {}).items()}

                def resolve(v):
                    if isinstance(v, list):
                        return [resolve(i) for i in v]
                    if isinstance(v, dict):
                        return {k: resolve(i) for k, i in v.items()}
                    return paths.get(v, v) if isinstance(v, str) else v

                value = resolve(value)
    elif "remoteProject" in row:
        value = row["remoteProject"]
    else:
        value = movie_project(video)
    from .revision_jobs import group_only

    from .project_paths import resolve_saved
    value = resolve_saved(value)
    output = resolve_saved((row.get("output") or {}).get("path"))
    source = int(row.get('sourceGroup',row.get('sourceGroups',{}).get(str(target),target)))
    if video:
        source = row.get("group")
        if source is None:
            candidates = {
                key
                for key, item in value.get("renderGroupOptions", {}).items()
                if (item.get("clip") or {}).get("path") in (video, output or video)
            }
            if not candidates:
                candidates = {str(frame.get("render_group", 0)) for frame in value["frames"]}
            if len(candidates) != 1:
                raise ValueError("The movie does not identify a single source group. No changes made.")
            source = candidates.pop()
    elif row.get("group") is not None and int(row["group"]) != target:
        raise ValueError("This render belongs to another group.")

    if direct:
        source = 0
    # Use the saved group context, even when a different group was active at save time.
    opts = value.setdefault("renderGroupOptions", {}).setdefault(str(source), {})
    entry = value.get("library", {}).get("groupAttachments", {}).get(str(source), {})
    if "clip" in entry and entry.get("revision", 0) >= opts.get("attachmentRevision", 0):
        opts["clip"] = entry["clip"]
    if video or (output and row.get("group") is not None):
        attach(value, video or output, source)
    payload = value if direct else group_only(value, source)
    payload.pop("library", None)
    payload = prepare_referenced_project(payload)
    token = uuid4().hex
    segments = project_segments(payload, token)
    authoring = payload.get("groupedSequence", {}).get("authoring")
    if authoring:
        from .models import Segment

        segments = [Segment.from_dict(item) for item in authoring]
        for segment, item in zip(segments, authoring):
            if item.get("archiveOriginal"):
                segment._archive_source = tuple(item["archiveOriginal"])
    if not segments:
        raise ValueError("This backup contains no clips for the selected group.")
    return payload, segments, project_audio_clips(payload.get("conditioningAudio", {}), token)


def browse(owner, group, video=None):
    from .ui import project_library_path

    root = project_library_path()

    def target_state():
        options = owner.render_group_options.get(str(group), {})
        return (
            owner.workspace_revision,
            owner._open_serial,
            owner.current_project_id,
            owner._edit_serial,
            tuple(s.id for s in owner.render_groups().get(group, ())),
            options.get("attachmentRevision", 0),
            (options.get("clip") or {}).get("path"),
        )

    scope = target_state()
    if not scope[4] or (video and str(scope[-1]) != str(video)):
        return
    key = owner.current_project_id
    peers = list(owner.network_render.peers.values()) if video else []
    target = owner.render_group_options.get(str(group), {}).get("groupName") or (
        f"Group {list(owner.render_groups()).index(group) + 1}"
    )

    def current():
        if target_state() != scope:
            fail("The project or group changed. Please select the group again.")
            return False
        return True

    def fail(message):
        owner.statusBar().showMessage("Project history · " + str(message), 15000)

    def ready(rows):
        if not current():
            return
        if not video:
            rows = [r for r in rows if r.get("group") is None or str(r["group"]) == str(group)]
        if not rows:
            QMessageBox.information(owner, "Group history", "No matching revisions found.")
            return
        dialog = Calendar(owner, rows, bool(video), target)
        if not dialog.exec() or not current():
            return
        row = dialog.list.currentItem().data(Qt.ItemDataRole.UserRole)

        def loaded(result):
            nonlocal scope
            if not current():
                return

            def replace(ok, *_):
                if not ok or not current():
                    return
                payload, segments, audio = result
                options = payload["renderGroupOptions"]["0"]
                if video:
                    # Keep the exact attached take, including its preview, crop and trim.
                    options["clip"] = owner.render_group_options[str(group)]["clip"].copy()
                owner.timeline_groups.install(
                    {"instance": uuid4().hex},
                    group,
                    payload,
                    segments,
                    audio,
                    set(),
                    detached=True,
                    recovery=True,
                )
                owner.save_library_project(
                    automatic=True, backup_title=f"Restored {target} · {row['title']}", restored_group=group
                )

            owner.save_library_project(automatic=True, backup_title="Before restore", done=replace)
            # Saving an unsaved draft assigns its library ID synchronously.
            if key is None and owner.current_project_id:
                scope = (*scope[:2], owner.current_project_id, *scope[3:])

        owner.start_disk_job(
            load_revision, (row, video, group), loaded, fail, activity=("Projects", "Read group revision")
        )

    owner.start_disk_job(
        matches,
        (root, key, str(video) if video else None, peers),
        ready,
        fail,
        activity=("Projects", "Find source video" if video else "Backup history"),
    )

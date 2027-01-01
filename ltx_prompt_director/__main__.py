import sys
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def migrate_settings() -> None:
    from .config_migration import migrate_settings as migrate
    migrate()


def launch_arguments(argv):
    parser=argparse.ArgumentParser(description='Prompt Director desktop editor')
    parser.add_argument('--project',type=Path,metavar='PATH',help='Open this Director project on launch')
    parser.add_argument('--render',action='store_true',help='Queue all project groups for rendering after loading --project')
    args,qt_args=parser.parse_known_args(argv)
    if args.render and args.project is None:parser.error('--render requires --project PATH')
    if args.project is not None:
        args.project=args.project.expanduser().resolve()
        if not args.project.is_file():parser.error(f'Project does not exist: {args.project}')
    return args,qt_args


def main() -> int:
    args,qt_args=launch_arguments(sys.argv[1:])
    from .video_runtime import configure_playback
    configure_playback()
    try:
        from PySide6.QtWidgets import QApplication
        from PySide6.QtCore import QTimer
        from .splash import StartupSplash
    except ModuleNotFoundError as error:
        if error.name and error.name.startswith("PySide6"):
            print(
                "Qt for Python is incomplete in this environment.\n"
                "Activate the project's virtual environment, then run:\n\n"
                "  python -m pip install --upgrade --force-reinstall PySide6-Essentials\n",
                file=sys.stderr,
            )
            return 2
        raise
    app = QApplication([sys.argv[0],*qt_args])
    app.setApplicationName("Prompt Director")
    app.setApplicationDisplayName("Prompt Director")
    app.setDesktopFileName("ltx-director-director")
    app.setOrganizationName("PromptDirector")
    splash = StartupSplash()
    app._director_splash = splash
    splash.show()
    from .config_migration import migrate_configuration, migration_locations

    status = deque(maxlen=1)
    window = None

    def prepare_configuration(locations):
        status.append("Checking application settings…")
        migrate_configuration(status.append, locations=locations)
        status.append("Checking pending settings restores…")
        from .storage_management import apply_pending_setup
        apply_pending_setup()
        if sys.platform.startswith("linux"):
            try:
                from .desktop import install_desktop_entry
                install_desktop_entry()
            except (OSError,ValueError) as error:
                print(f"Desktop entry installation skipped: {error}", file=sys.stderr)

    with ThreadPoolExecutor(max_workers=1) as pool:
        preparation = pool.submit(prepare_configuration, migration_locations())
        timer = QTimer(app, interval=40)

        def finish_startup():
            nonlocal window
            if status:
                splash.set_status(status.popleft())
            if not preparation.done():
                return
            timer.stop()
            try:
                preparation.result()
            except Exception as error:
                from PySide6.QtWidgets import QMessageBox
                splash.hide()
                QMessageBox.critical(None, "Configuration migration failed",
                                     f"Migration can be retried on the next launch.\n\n{error}")
                app.exit(2)
                return
            splash.set_status("Loading workspace and project tools…")
            try:
                from .ui import MainWindow
                window = MainWindow(startup_project=args.project, startup_render=args.render)
                splash.set_status("Restoring editor layout…")
                window.prepare_startup_layout()
                window.show()
                from .ui_stalls import monitor
                monitor(app)
            except Exception:
                sys.excepthook(*sys.exc_info())
                app.exit(2)

        timer.timeout.connect(finish_startup)
        timer.start()
        return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

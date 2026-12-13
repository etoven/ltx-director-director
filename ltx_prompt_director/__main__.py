import sys
import argparse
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
        from .ui import MainWindow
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
    if sys.platform.startswith("linux"):
        try:
            from .desktop import install_desktop_entry
            install_desktop_entry()
        except (OSError,ValueError) as error:
            print(f"Desktop entry installation skipped: {error}", file=sys.stderr)
    app = QApplication([sys.argv[0],*qt_args])
    app.setApplicationName("Prompt Director")
    app.setApplicationDisplayName("Prompt Director")
    app.setDesktopFileName("ltx-director-director")
    app.setOrganizationName("PromptDirector")
    splash = StartupSplash()
    app._director_splash = splash
    splash.show()
    app.processEvents()
    try:
        from .config_migration import migrate_configuration
        def migration_progress(message):
            splash.set_status(message);app.processEvents()
        migrate_configuration(migration_progress)
        from .storage_management import apply_pending_setup
        splash.set_status("Checking pending settings restores…")
        app.processEvents()
        apply_pending_setup()
    except (OSError,ValueError) as error:
        from PySide6.QtWidgets import QMessageBox
        splash.hide()
        QMessageBox.critical(None,'Configuration migration failed',
                             f'Your previous files are unchanged. Migration can be retried on the next launch.\n\n{error}')
        return 2
    splash.set_status('Loading workspace and project tools…')
    app.processEvents()
    window = MainWindow(startup_project=args.project,startup_render=args.render)
    splash.set_status('Restoring editor layout…')
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

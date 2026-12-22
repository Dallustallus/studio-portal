import os
import secrets
import sys
from pathlib import Path

import click
from flask import Flask

from . import db


def _package_root() -> Path:
    """Directory that contains the `app` package (source tree or PyInstaller extract)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def _secret_key(instance: Path) -> str:
    env = (os.environ.get("SECRET_KEY") or "").strip()
    if env:
        return env
    path = instance / "secret_key"
    try:
        stored = path.read_text(encoding="utf-8").strip()
    except OSError:
        stored = ""
    if stored:
        return stored
    value = secrets.token_hex(32)
    path.write_text(value, encoding="utf-8")
    return value


def create_app(test_config=None) -> Flask:
    from . import launcher

    root = _package_root()
    # Writable data never lives inside a frozen bundle.
    instance, _src = launcher.resolve_instance()
    instance = Path(instance)
    instance.mkdir(parents=True, exist_ok=True)

    app = Flask(
        __name__,
        instance_path=str(instance),
        template_folder=str(root / "app" / "templates"),
        static_folder=str(root / "app" / "static"),
    )
    app.config.update(
        SECRET_KEY=_secret_key(instance),
        DATABASE=str(instance / "studio.db"),
        UPLOAD_DIR=str(instance / "uploads"),
        MAX_CONTENT_LENGTH=300 * 1024 * 1024,
        NO_SCHEDULER=os.environ.get("STUDIO_NO_SCHEDULER") == "1",
        BOUND_HOST=launcher.resolve_bind()[0],
    )
    if test_config:
        app.config.update(test_config)
    Path(app.config["UPLOAD_DIR"], "plugins").mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_DIR"], "tracks").mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_DIR"], "covers").mkdir(parents=True, exist_ok=True)
    Path(app.config["UPLOAD_DIR"], "manuals").mkdir(parents=True, exist_ok=True)

    db.init_db(app)
    app.teardown_appcontext(db.close_db)
    with app.app_context():
        from .services.bounce_analyse import recover_interrupted

        recover_interrupted()

    from .blueprints import core, plugins, projects, plugin_tools, system

    app.register_blueprint(core.bp)
    app.register_blueprint(projects.bp)
    app.register_blueprint(plugins.bp)
    app.register_blueprint(plugin_tools.bp)
    app.register_blueprint(system.bp)

    @app.before_request
    def _start_scheduler():
        # started on the first request, i.e. only in the process that actually serves the app
        if not app.extensions.get("autobackup_started") and not app.config.get("NO_SCHEDULER"):
            from .services import autobackup
            autobackup.start(app)

    @app.context_processor
    def inject_globals():
        from . import themes
        from .version import APP_NAME, APP_VERSION

        appearance = db.get_setting("appearance", themes.DEFAULT_APPEARANCE)
        return {
            "nav_projects": projects.sidebar_projects(),
            "nav_archived": projects.sidebar_projects(archived=True),
            "nav_collections": plugin_tools.sidebar_collections(),
            "theme_css": themes.style_block(appearance),
            "app_name": APP_NAME,
            "app_version": APP_VERSION,
        }

    @app.cli.command("import-plugins")
    @click.argument("report", type=click.Path(exists=True, dir_okay=False))
    def import_plugins_cmd(report):
        """Import a Cubase 'Plug-in report.txt' into the catalogue."""
        from .services.cubase import decode_report, import_report

        s = import_report(decode_report(Path(report).read_bytes()), filename=Path(report).name)
        click.echo(
            f"{s['found']} in report: {len(s['new'])} new, {len(s['changed'])} changed, "
            f"{len(s['missing'])} missing, {len(s['restored'])} restored."
        )

    return app

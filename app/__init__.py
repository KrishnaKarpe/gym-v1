from flask import Flask
from .config import load_config
from .storage import CSVStorage
from .routes import register_routes


def create_app(test_config=None):
    app = Flask(__name__)
    config = load_config(app.root_path)
    app.config.update(config)
    if test_config:
        app.config.update(test_config)
    app.secret_key = app.config["SESSION_SECRET"]
    app.jinja_env.cache = {}
    app.jinja_env.auto_reload = True
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 0
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = False
    app.extensions["storage"] = CSVStorage(app.config["DATA_DIR"], app.config["BACKUP_DIR"])
    register_routes(app)
    return app

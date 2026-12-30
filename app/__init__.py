import os
from flask import Flask


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        KE_MODE=os.getenv("KE_MODE", "real"),
        KE_BACKEND=os.getenv("KE_BACKEND", "local"),
        KE_GRAPHDB_ENDPOINT=os.getenv("KE_GRAPHDB_ENDPOINT"),
    )
    if config:
        app.config.update(config)
    from .routes import bp

    app.register_blueprint(bp)
    return app

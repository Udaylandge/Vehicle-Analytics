"""Flask application factory."""

import json
import logging
import sys
import time
from typing import Any

from flask import Flask, jsonify
from flask_cors import CORS
from werkzeug.exceptions import HTTPException

from .config import Settings
from .db import DatabasePool
from .routes import api_bp, media_bp
from .schemas import ValidationError
from .sse import EventBroker


class JsonFormatter(logging.Formatter):
    """Emit compact structured JSON logs for container aggregation."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def _configure_logging(level_name: str) -> None:
    root = logging.getLogger()
    root.setLevel(getattr(logging, level_name, logging.INFO))
    if not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)


def _error_response(status_code: int, code: str, message: str, details: dict[str, Any] | None = None):
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return jsonify(body), status_code


def create_app(settings: Settings | None = None, db_pool: Any = None) -> Flask:
    cfg = settings or Settings.from_env()
    _configure_logging(cfg.log_level)

    cfg.media_dir.mkdir(parents=True, exist_ok=True)

    app = Flask(__name__)
    origins: Any = "*" if "*" in cfg.cors_origins else (list(cfg.cors_origins) or "*")
    CORS(
        app,
        resources={r"/api/*": {"origins": origins}, r"/media/*": {"origins": origins}},
        supports_credentials=False,
    )

    app.extensions["settings"] = cfg
    app.extensions["started_at"] = time.monotonic()
    app.extensions["event_broker"] = EventBroker()
    app.extensions["detector_heartbeats"] = {}
    app.extensions["db_pool"] = db_pool if db_pool is not None else DatabasePool(cfg)

    app.register_blueprint(api_bp)
    app.register_blueprint(media_bp)

    @app.errorhandler(ValidationError)
    def handle_validation_error(exc: ValidationError):
        return _error_response(400, "validation_error", exc.message, exc.details)

    @app.errorhandler(HTTPException)
    def handle_http_error(exc: HTTPException):
        code = exc.name.lower().replace(" ", "_")
        return _error_response(exc.code or 500, code, exc.description or exc.name)

    @app.errorhandler(Exception)
    def handle_unexpected_error(exc: Exception):
        app.logger.exception("unhandled server error: %s", exc)
        return _error_response(500, "internal_error", "Internal server error")

    return app

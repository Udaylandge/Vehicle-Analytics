"""Gunicorn configuration for production single-node SSE + REST API."""

import os

bind = f"{os.getenv('BACKEND_HOST', '0.0.0.0')}:{os.getenv('BACKEND_PORT', '8000')}"
# Keep 1 worker with gthread so the in-process SSE broker fans out to all UI clients.
workers = int(os.getenv("GUNICORN_WORKERS", "1"))
worker_class = "gthread"
threads = int(os.getenv("GUNICORN_THREADS", "8"))
timeout = 0  # Allow long-lived SSE streams without worker kill
graceful_timeout = 30
keepalive = 5
accesslog = "-"
errorlog = "-"

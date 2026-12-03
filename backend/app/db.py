"""Thread-safe PostgreSQL connection pooling."""

from contextlib import contextmanager
import logging
from typing import Iterator

from psycopg2.pool import ThreadedConnectionPool

from .config import Settings

logger = logging.getLogger(__name__)


class DatabasePool:
    """Thin wrapper around psycopg2's ThreadedConnectionPool."""

    def __init__(self, settings: Settings):
        self._pool = ThreadedConnectionPool(
            minconn=settings.db_pool_min,
            maxconn=settings.db_pool_max,
            host=settings.db_host,
            port=settings.db_port,
            dbname=settings.db_name,
            user=settings.db_user,
            password=settings.db_password,
            connect_timeout=5,
        )

    @contextmanager
    def connection(self) -> Iterator:
        conn = self._pool.getconn()
        try:
            yield conn
        except Exception:
            if not conn.closed:
                conn.rollback()
            raise
        finally:
            self._pool.putconn(conn, close=bool(conn.closed))

    def ping(self) -> bool:
        with self.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                cur.fetchone()
        return True

    def close(self) -> None:
        self._pool.closeall()
        logger.info("database connection pool closed")

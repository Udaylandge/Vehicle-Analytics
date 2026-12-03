"""Apply pending SQL migrations in database/migrations/ against PostgreSQL."""

from pathlib import Path
import os
import sys
import psycopg2
from dotenv import load_dotenv

load_dotenv()

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def apply_migrations() -> None:
    conn = psycopg2.connect(
        host=os.getenv("DB_HOST", "127.0.0.1"),
        port=int(os.getenv("DB_PORT", "5432")),
        dbname=os.getenv("DB_NAME", "vehicle_analytics"),
        user=os.getenv("DB_USER", "vehicle_admin"),
        password=os.getenv("DB_PASSWORD", ""),
    )
    conn.autocommit = False

    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version VARCHAR(255) PRIMARY KEY,
                    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                """
            )
        conn.commit()

        files = sorted(MIGRATIONS_DIR.glob("*.sql"))
        for sql_file in files:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM schema_migrations WHERE version = %s;",
                    (sql_file.name,),
                )
                if cur.fetchone():
                    print(f"[skip] {sql_file.name}")
                    continue

                cur.execute(sql_file.read_text(encoding="utf-8"))
                cur.execute(
                    "INSERT INTO schema_migrations (version) VALUES (%s) ON CONFLICT DO NOTHING;",
                    (sql_file.name,),
                )
            conn.commit()
            print(f"[applied] {sql_file.name}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        apply_migrations()
    except Exception as exc:
        print(f"Migration failed: {exc}", file=sys.stderr)
        sys.exit(1)

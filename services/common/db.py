"""Database helpers. Every service has its OWN database on the shared Postgres server."""
import os
import time

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

DATABASE_URL = os.environ["DATABASE_URL"]                  # this service's database
ADMIN_DATABASE_URL = os.environ.get("ADMIN_DATABASE_URL")  # same server, database "postgres"


def get_conn():
    """Open a connection (rows come back as dicts). Used in a `with` block it
    commits on success, rolls back on error and closes the connection."""
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def _ensure_database():
    """Create this service's database if it does not exist yet."""
    if not ADMIN_DATABASE_URL:
        return
    name = conninfo_to_dict(DATABASE_URL)["dbname"]
    with psycopg.connect(ADMIN_DATABASE_URL, autocommit=True) as conn:  # CREATE DATABASE needs autocommit
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
        if not exists:
            try:
                conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            except psycopg.errors.DuplicateDatabase:
                pass  # another replica created it first


def init_db(schema_file, retries=30, delay=2):
    """Wait for Postgres, create the database if needed, then apply schema.sql."""
    with open(schema_file) as f:
        schema = f.read()
    for attempt in range(1, retries + 1):
        try:
            _ensure_database()
            with get_conn() as conn:
                conn.execute("SELECT pg_advisory_xact_lock(7011)")  # one replica at a time
                conn.execute(schema)
            print("[db] ready", flush=True)
            return
        except psycopg.OperationalError as error:
            print(f"[db] not ready (attempt {attempt}/{retries}): {error}", flush=True)
            time.sleep(delay)
    raise RuntimeError("Could not connect to PostgreSQL")

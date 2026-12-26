import os
import secrets
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from psycopg2 import InterfaceError, OperationalError
from psycopg2.extensions import connection
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

pool = None
size = int(os.getenv("POOL_SIZE", "8"))
slots = threading.BoundedSemaphore(size)
geo = os.getenv("POSTGIS", "0") == "1"


class PooledConnection(connection):
    last_used = float("-inf")


def uid():
    return secrets.token_hex(16)


def _checkout():
    # A suspended function can resume with every pooled socket stale.
    # Probe only idle connections, before any application SQL can run.
    for attempt in range(size + 1):
        conn = pool.getconn()
        try:
            if conn.closed or time.monotonic() - conn.last_used >= 60:
                with conn.cursor() as probe:
                    probe.execute("SELECT 1")
            return conn
        except (InterfaceError, OperationalError):
            pool.putconn(conn, close=True)
            if attempt == size:
                raise
        except Exception:
            pool.putconn(conn, close=True)
            raise


@contextmanager
def transaction():
    with slots:
        conn = _checkout()
        try:
            with conn, conn.cursor(cursor_factory=RealDictCursor) as cur:
                yield cur
        finally:
            conn.last_used = time.monotonic()
            pool.putconn(conn)


def one(c, sql, *args):
    c.execute(sql, args)
    return c.fetchone()


def init():
    global pool
    pool = ThreadedConnectionPool(
        size, size, os.environ["DATABASE_URL"], connection_factory=PooledConnection
    )
    with transaction() as c:
        # Even CREATE INDEX IF NOT EXISTS can take a conflicting table lock.
        # Skip DDL on cold starts once the deployed schema version is installed.
        def ready():
            return one(
                c,
                """SELECT to_regclass('tomato_schema_v2') IS NOT NULL
                AND (NOT %s OR to_regclass('loc_geo') IS NOT NULL) AS ok""",
                geo,
            )["ok"]

        if ready():
            return
        c.execute("SELECT pg_advisory_xact_lock(701982)")
        if ready():
            return
        c.execute(Path(__file__).with_name("schema.sql").read_text())
        if geo:
            c.execute("CREATE EXTENSION IF NOT EXISTS postgis")
            c.execute("""CREATE INDEX IF NOT EXISTS loc_geo ON locations
                         USING gist ((ST_SetSRID(ST_MakePoint(lng,lat),4326)::geography))""")
        c.execute(
            "CREATE TABLE IF NOT EXISTS tomato_schema_v2 (installed_at timestamptz DEFAULT now())"
        )

import psycopg2
from psycopg2 import sql
from contextlib import contextmanager
from app.config import PG_DSN, PG_SCHEMAS

def connect():
    conn = psycopg2.connect(**PG_DSN)
    conn.autocommit = False
    with conn.cursor() as cur:
        cur.execute(sql.SQL("set search_path to {};").format(
            sql.SQL(", ").join(map(sql.Identifier, PG_SCHEMAS))
        ))
    return conn

@contextmanager
def pg_conn():
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

#!/usr/bin/env python3
import os
import sys
import psycopg2
from psycopg2 import sql
from urllib.parse import quote_plus
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from dotenv import load_dotenv, find_dotenv

# ---------------- .env ----------------
load_dotenv(find_dotenv(), override=True)

# --- PG ---
PG_DSN = dict(
    host=os.getenv("PG_HOST", "localhost"),
    port=int(os.getenv("PG_PORT", "5433")),
    user=os.getenv("PG_USER", "liza_sek"),
    password=os.getenv("PG_PASSWORD", "12345"),
    dbname=os.getenv("PG_DATABASE", "liza_sek"),
)
# какие схемы чистим (через запятую)
PG_SCHEMAS = [s.strip() for s in os.getenv("PG_SCHEMAS", "farm_project,public").split(",") if s.strip()]

# --- Mongo ---
MONGO_USER = os.getenv("MONGO_USER")
MONGO_PASS = os.getenv("MONGO_PASS")
MONGO_HOST = os.getenv("MONGO_HOST", "127.0.0.1")
MONGO_PORT = os.getenv("MONGO_PORT", "27018")
MONGO_AUTH_DB = os.getenv("MONGO_AUTH_DB", "admin")
MONGO_DB = os.getenv("MONGO_DB", "farm_vitrine")
MONGO_COLLECTION = os.getenv("MONGO_COLLECTION", "catalogItems")
# если TRUE — чистим все коллекции в БД, иначе только MONGO_COLLECTION
MONGO_WIPE_ALL_COLLECTIONS = os.getenv("MONGO_WIPE_ALL_COLLECTIONS", "false").lower() in ("1","true","yes","on")

# ---------------- Mongo: очистка ----------------
def cleanup_mongo():
    if not (MONGO_USER and MONGO_PASS):
        print("[Mongo] пропущено: нет MONGO_USER/MONGO_PASS")
        return
    uri = f"mongodb://{MONGO_USER}:{quote_plus(MONGO_PASS)}@{MONGO_HOST}:{MONGO_PORT}/?authSource={MONGO_AUTH_DB}"
    try:
        mc = MongoClient(uri, serverSelectionTimeoutMS=5000)
        mc.admin.command("ping")
        db = mc[MONGO_DB]
        if MONGO_WIPE_ALL_COLLECTIONS:
            names = [n for n in db.list_collection_names() if not n.startswith("system.")]
            total_deleted = 0
            for name in names:
                deleted = db[name].delete_many({}).deleted_count
                total_deleted += deleted
                print(f"[Mongo] cleared: {name} -> {deleted} docs")
            print(f"[Mongo] DONE (all collections). Total removed: {total_deleted}")
        else:
            col = db[MONGO_COLLECTION]
            before = col.estimated_document_count()
            deleted = col.delete_many({}).deleted_count
            after = col.estimated_document_count()
            print(f"[Mongo] {MONGO_DB}.{MONGO_COLLECTION}: before={before}, deleted={deleted}, after={after}")
    except PyMongoError as e:
        print("[ERR] Mongo cleanup failed:", e, file=sys.stderr)
        # не выходим жёстко — пусть Postgres всё равно почистится

# ---------------- Postgres: очистка ----------------
def fetch_all_tables(conn, schemas):
    """
    Возвращает список (schema, table) только для обычных таблиц (relkind='r')
    в заданных схемах. Исключаем служебные схемы.
    """
    with conn.cursor() as cur:
        cur.execute("""
            SELECT n.nspname AS schema, c.relname AS table
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE c.relkind = 'r'
              AND n.nspname = ANY(%s)
              AND n.nspname NOT IN ('pg_catalog','information_schema')
            ORDER BY n.nspname, c.relname;
        """, (schemas,))
        return cur.fetchall()

def truncate_all(conn, tables):
    """
    Делает TRUNCATE TABLE schema.table, ... RESTART IDENTITY CASCADE
    безопасно через psycopg2.sql, чтобы экранировать идентификаторы.
    """
    if not tables:
        print("[PG] Нет таблиц для очистки в выбранных схемах.")
        return
    idents = [sql.SQL("{}.{}").format(sql.Identifier(s), sql.Identifier(t)) for s, t in tables]
    query = sql.SQL("TRUNCATE TABLE {} RESTART IDENTITY CASCADE;").format(sql.SQL(", ").join(idents))
    with conn.cursor() as cur:
        cur.execute(query)

def show_target_and_counts(conn, tables, title):
    print(f"[PG] --- {title} ---")
    with conn.cursor() as cur:
        cur.execute("SELECT inet_server_addr(), inet_server_port(), current_database(), current_user;")
        addr, port, db, usr = cur.fetchone()
        print(f"[PG] server={addr}:{port} db={db} user={usr}")
        # короткий отчёт: сколько строк в паре первых «крупных» таблиц, если есть
        sample = tables[:8]  # ограничим вывод
        for s, t in sample:
            cur.execute(sql.SQL("SELECT count(*) FROM {}.{};").format(sql.Identifier(s), sql.Identifier(t)))
            cnt = cur.fetchone()[0]
            print(f"[PG] {s}.{t}: {cnt}")

def cleanup_postgres():
    try:
        with psycopg2.connect(**PG_DSN) as conn:
            tables = fetch_all_tables(conn, PG_SCHEMAS)
            if not tables:
                print(f"[PG] В схемах {PG_SCHEMAS} не найдено таблиц.")
                return
            show_target_and_counts(conn, tables, "BEFORE")
            truncate_all(conn, tables)
            conn.commit()
            show_target_and_counts(conn, tables, "AFTER")
            print(f"[PG] DONE. TRUNCATE выполнен для {len(tables)} таблиц в схемах {PG_SCHEMAS}.")
    except psycopg2.Error as e:
        print("[ERR] Postgres cleanup failed:", e, file=sys.stderr)
        sys.exit(3)

def main():
    cleanup_mongo()
    cleanup_postgres()
    print("[DONE] All data cleared. Structures and indexes remain.")

if __name__ == "__main__":
    main()

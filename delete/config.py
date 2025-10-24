# delete/config.py
import os
from urllib.parse import quote_plus
from dotenv import load_dotenv, find_dotenv

# Загружаем .env, но модуль остаётся независим от app/
load_dotenv(find_dotenv(), override=True)

# --- Postgres ---
PG = {
    "host": os.getenv("PG_HOST", "localhost"),
    "port": int(os.getenv("PG_PORT", "5433")),
    "user": os.getenv("PG_USER", "liza_sek"),
    "password": os.getenv("PG_PASSWORD", "12345"),
    "dbname": os.getenv("PG_DATABASE", "liza_sek"),
}
PG_SCHEMA_DEFAULT = os.getenv("PG_SCHEMA", "farm_project")

# --- Mongo ---
MONGO_USER = os.getenv("MONGO_USER")
MONGO_PASS = os.getenv("MONGO_PASS")
MONGO_HOST = os.getenv("MONGO_HOST", "127.0.0.1")
MONGO_PORT = os.getenv("MONGO_PORT", "27018")
MONGO_AUTH_DB = os.getenv("MONGO_AUTH_DB", "admin")
MONGO_DB = os.getenv("MONGO_DB", "farm_vitrine")
MONGO_COLLECTION = os.getenv("MONGO_COLLECTION", "catalogItems")

def mongo_uri() -> str:
    if MONGO_USER and MONGO_PASS:
        return (
            "mongodb://"
            f"{MONGO_USER}:{quote_plus(MONGO_PASS)}@{MONGO_HOST}:{MONGO_PORT}"
            f"/?authSource={MONGO_AUTH_DB}"
        )
    # dev без авторизации
    return f"mongodb://{MONGO_HOST}:{MONGO_PORT}"

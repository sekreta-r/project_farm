# update/config.py
import os
from urllib.parse import quote_plus
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv(), override=True)

PG = {
    "host": os.getenv("PG_HOST", "localhost"),
    "port": int(os.getenv("PG_PORT", "5433")),
    "user": os.getenv("PG_USER", "liza_sek"),
    "password": os.getenv("PG_PASSWORD", "12345"),
    "dbname": os.getenv("PG_DATABASE", "liza_sek"),
}
PG_SCHEMA = os.getenv("PG_SCHEMA", "farm_project")

MONGO = {
    "user": os.getenv("MONGO_USER"),
    "pass": os.getenv("MONGO_PASS"),
    "host": os.getenv("MONGO_HOST", "127.0.0.1"),
    "port": os.getenv("MONGO_PORT", "27018"),
    "auth_db": os.getenv("MONGO_AUTH_DB", "admin"),
    "db": os.getenv("MONGO_DB", "farm_vitrine"),
    "col": os.getenv("MONGO_COLLECTION", "catalogItems"),
}

def mongo_uri() -> str:
    if MONGO["user"] and MONGO["pass"]:
        return (
            "mongodb://"
            f"{MONGO['user']}:{quote_plus(MONGO['pass'])}"
            f"@{MONGO['host']}:{MONGO['port']}?authSource={MONGO['auth_db']}"
        )
    return f"mongodb://{MONGO['host']}:{MONGO['port']}"

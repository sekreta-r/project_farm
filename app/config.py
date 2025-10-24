from dotenv import load_dotenv, find_dotenv
import os

load_dotenv(find_dotenv(), override=True)

PG_DSN = dict(
    host=os.getenv("PG_HOST", "localhost"),
    port=int(os.getenv("PG_PORT", "5433")),
    user=os.getenv("PG_USER", "liza_sek"),
    password=os.getenv("PG_PASSWORD", "12345"),
    dbname=os.getenv("PG_DATABASE", "liza_sek"),
)
PG_SCHEMAS = [s.strip() for s in os.getenv("PG_SCHEMAS", "farm_project,public").split(",") if s.strip()]

MONGO_USER = os.getenv("MONGO_USER")
MONGO_PASS = os.getenv("MONGO_PASS")
MONGO_HOST = os.getenv("MONGO_HOST", "127.0.0.1")
MONGO_PORT = os.getenv("MONGO_PORT", "27018")
MONGO_AUTH_DB = os.getenv("MONGO_AUTH_DB", "admin")
MONGO_DB = os.getenv("MONGO_DB", "farm_vitrine")
MONGO_COLLECTION = os.getenv("MONGO_COLLECTION") or os.getenv("MONGO_COLL", "catalogItems")

DEFAULT_MARKUP_PCT = float(os.getenv("DEFAULT_MARKUP_PCT", "15.0"))

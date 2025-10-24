from urllib.parse import quote_plus
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from app import config as cfg
import sys

def _build_mongo_uri() -> str | None:
    if not (cfg.MONGO_USER and cfg.MONGO_PASS):
        return None
    return (
        f"mongodb://{cfg.MONGO_USER}:{quote_plus(cfg.MONGO_PASS)}@"
        f"{cfg.MONGO_HOST}:{cfg.MONGO_PORT}/?authSource={cfg.MONGO_AUTH_DB}"
    )

def _ensure_indexes(col):
    existing = col.index_information()

    def has_index(keys, unique=False):
        for info in existing.values():
            if info.get("key") == keys and bool(info.get("unique", False)) == bool(unique):
                return True
        return False

    keys_uq = [("pharmacyId", 1), ("medicamentId", 1)]
    if not has_index(keys_uq, unique=True):
        try:
            col.create_index(keys_uq, name="uq_pharmacy_medicament", unique=True)
        except PyMongoError as e:
            if getattr(e, "details", {}).get("code") != 85:
                raise
    if not has_index([("pharmacyId", 1)], unique=False):
        col.create_index([("pharmacyId", 1)], name="by_pharmacy")
    if not has_index([("name", 1)], unique=False):
        col.create_index([("name", 1)], name="by_name")

def mongo_coll_safe():
    uri = _build_mongo_uri()
    if not uri:
        print("[WARN] Mongo отключён: нет MONGO_USER/MONGO_PASS. Витрина будет пропущена.", file=sys.stderr)
        return None, None
    try:
        mc = MongoClient(uri, serverSelectionTimeoutMS=5000, connectTimeoutMS=20000, socketTimeoutMS=20000)
        mc.admin.command("ping")
        col = mc[cfg.MONGO_DB][cfg.MONGO_COLLECTION]
        _ensure_indexes(col)
        return mc, col
    except PyMongoError as e:
        print(f"[WARN] Mongo недоступен ({e}). Пропускаем write-through.", file=sys.stderr)
        return None, None

def has_mongo(mc, col) -> bool:
    return (mc is not None) and (col is not None)

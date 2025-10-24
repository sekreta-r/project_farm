# delete/mongo_delete.py
from typing import Optional
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from .config import mongo_uri, MONGO_DB, MONGO_COLLECTION

def _client() -> MongoClient:
    return MongoClient(mongo_uri(), serverSelectionTimeoutMS=5000)

def delete_card(pharmacy_id: int, medicament_id: int, *, use_compound_fields: bool = True) -> bool:
    """
    Удаляет одну карточку витрины.
    Возвращает True, если удалено; False — если не найдено.

    use_compound_fields=True — фильтр по полям {pharmacyId, medicamentId}
    use_compound_fields=False — фильтр по _id = f"ph:{pharmacy_id}:med:{medicament_id}"
    """
    try:
        mc = _client()
        mc.admin.command("ping")
        col = mc[MONGO_DB][MONGO_COLLECTION]

        if use_compound_fields:
            flt = {"pharmacyId": int(pharmacy_id), "medicamentId": int(medicament_id)}
        else:
            flt = {"_id": f"ph:{int(pharmacy_id)}:med:{int(medicament_id)}"}

        res = col.delete_one(flt)
        return bool(res.deleted_count)
    except PyMongoError as e:
        raise RuntimeError(f"Mongo delete failed: {e}")

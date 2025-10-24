# update/mongo_sync.py
from typing import Dict, Any, List
from pymongo import MongoClient
from pymongo.errors import PyMongoError
import psycopg2
from psycopg2 import sql
from .config import mongo_uri, MONGO, PG, PG_SCHEMA

def _pg():
    return psycopg2.connect(**PG)

def _mongo() -> MongoClient:
    return MongoClient(mongo_uri(), serverSelectionTimeoutMS=5000)

def _pharmacies_with_stock(conn, med_id: int) -> List[int]:
    with conn.cursor() as cur:
        cur.execute(sql.SQL("""
            WITH pu AS (
                SELECT p.pharmacy_id, pi.medicament_id, SUM(pi.qty) AS in_qty
                FROM {}.purchase_item pi
                JOIN {}.purchase p ON p.id = pi.purchase_id
                WHERE pi.medicament_id = %s
                GROUP BY 1,2
            ),
            sa AS (
                SELECT s.pharmacy_id, si.medicament_id, SUM(si.qty) AS out_qty
                FROM {}.sale_item si
                JOIN {}.sale s ON s.id = si.sale_id
                WHERE si.medicament_id = %s
                GROUP BY 1,2
            )
            SELECT DISTINCT COALESCE(pu.pharmacy_id, sa.pharmacy_id) AS pharmacy_id
            FROM pu FULL JOIN sa USING (pharmacy_id, medicament_id)
            WHERE COALESCE(pu.in_qty,0) - COALESCE(sa.out_qty,0) > 0
            ORDER BY 1
        """).format(
            sql.Identifier(PG_SCHEMA), sql.Identifier(PG_SCHEMA),
            sql.Identifier(PG_SCHEMA), sql.Identifier(PG_SCHEMA)
        ), (med_id, med_id))
        return [r[0] for r in cur.fetchall()]

def _load_medicament_attrs(conn, med_id: int) -> Dict[str, Any]:
    with conn.cursor() as cur:
        cur.execute(sql.SQL("""
            SELECT
                m.name,
                df.name AS dosage_form,
                m.dosage_amount::double precision AS dosage_amount,  -- <- важно: float вместо Decimal
                u.name AS dosage_uom,
                a.name AS active_substance,
                m.min_age_years,
                m.indication
            FROM {}.medicament m
            JOIN {}.dosage_form df ON df.id = m.dosage_form_id
            JOIN {}.active_substance a ON a.id = m.active_substance_id
            LEFT JOIN {}.uom u ON u.id = m.dosage_uom_id
            WHERE m.id = %s
        """).format(
            sql.Identifier(PG_SCHEMA), sql.Identifier(PG_SCHEMA),
            sql.Identifier(PG_SCHEMA), sql.Identifier(PG_SCHEMA)
        ), (med_id,))
        row = cur.fetchone()
        if not row:
            raise ValueError(f"medicament id={med_id} не найден для write-through")
        keys = [
            "name", "dosage_form", "dosage_amount", "dosage_uom",
            "active_substance", "min_age_years", "indication"
        ]
        return dict(zip(keys, row))

def update_showcase_attributes(med_id: int) -> int:
    """
    Обновляет паспортные атрибуты карточек Mongo по всем аптекам с положительным остатком.
    Возвращает количество upsert-ов.
    """
    with _pg() as conn:
        pharmacies = _pharmacies_with_stock(conn, med_id)
        attrs = _load_medicament_attrs(conn, med_id)

    if not pharmacies:
        return 0

    mc = _mongo()
    mc.admin.command("ping")
    col = mc[MONGO["db"]][MONGO["col"]]

    upserts = 0
    for ph in pharmacies:
        # если у тебя в коллекции ключи называются иначе — поправь маппинг ниже
        flt = {"pharmacyId": ph, "medicamentId": med_id}
        update_doc = {
            "$set": {
                **attrs,
                "updatedAt": __import__("datetime").datetime.utcnow()
            }
        }
        # upsert=False, потому что карточки появляются на поступлении/цене; здесь мы обновляем уже существующие
        # если хочешь создавать, поменяй на upsert=True
        res = col.update_one(flt, update_doc, upsert=False)
        if res.matched_count:
            upserts += 1
    return upserts

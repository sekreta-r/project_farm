from typing import Any, Dict, Optional
from datetime import datetime, timezone, date  # <-- добавили date

# ---------- PG helpers ----------
def calc_stock_for_pair(cur, pharmacy_id: int, medicament_id: int) -> int:
    cur.execute("""
        with pu as (
          select sum(pi.qty)::bigint as qty_in
          from purchase_item pi join purchase p on p.id = pi.purchase_id
          where p.pharmacy_id = %s and pi.medicament_id = %s
        ),
        sa as (
          select sum(si.qty)::bigint as qty_out
          from sale_item si join sale s on s.id = si.sale_id
          where s.pharmacy_id = %s and si.medicament_id = %s
        )
        select coalesce((select qty_in from pu),0) - coalesce((select qty_out from sa),0) as stock_qty
    """, (pharmacy_id, medicament_id, pharmacy_id, medicament_id))
    r = cur.fetchone()
    return int(r[0] or 0)

def get_sale_price(cur, pharmacy_id: int, medicament_id: int) -> Optional[float]:
    cur.execute("""
        select sale_price::numeric from pricing_current
        where medicament_id=%s and pharmacy_id=%s
    """, (medicament_id, pharmacy_id))
    r = cur.fetchone()
    return None if not r or r[0] is None else float(r[0])

def fetch_medicament_attrs(cur, medicament_id: int) -> Dict[str, Any]:
    cur.execute("""
        with mp as (
          select mp.medicament_id, string_agg(p.name, ', ' order by p.name) as purposes
          from medicament_purpose mp
          join purpose p on p.id = mp.purpose_id
          where mp.medicament_id = %s
          group by 1
        )
        select m.name, df.name, m.dosage_amount, u.symbol, asub.name,
               coalesce(mp.purposes,''), m.indication, m.min_age_years,
               m.state_reg_number, m.state_reg_date
        from medicament m
        left join dosage_form df on df.id = m.dosage_form_id
        left join uom u on u.id = m.dosage_uom_id
        left join active_substance asub on asub.id = m.active_substance_id
        left join mp on mp.medicament_id = m.id
        where m.id = %s
    """, (medicament_id, medicament_id))
    row = cur.fetchone()
    if not row:
        raise RuntimeError(f"Медикамент id={medicament_id} не найден")
    (name, dform, damount, duom, asub, purposes, indication, min_age, reg_no, reg_date) = row
    return {
        "name": name,
        "dosageForm": dform,
        "dosageAmount": float(damount) if damount is not None else None,
        "dosageUom": duom,
        "activeSubstance": asub,
        "purposes": purposes.split(", ") if purposes else [],
        "indication": indication or "",
        "minAgeYears": min_age,
        "stateRegNumber": reg_no,
        "stateRegDate": reg_date,  # тут остаётся date, нормализуем ниже перед Mongo
    }

def fetch_pharmacy_name(cur, pharmacy_id: int) -> str:
    cur.execute("select name from pharmacy where id=%s", (pharmacy_id,))
    r = cur.fetchone()
    return r[0] if r else f"#{pharmacy_id}"

# ---------- Mongo helpers ----------

def _normalize_for_bson(v: Any):
    """Приводим значение к виду, который может сериализовать BSON."""
    if isinstance(v, date) and not isinstance(v, datetime):
        # date -> полночь UTC
        return datetime(v.year, v.month, v.day, tzinfo=timezone.utc)
    if isinstance(v, list):
        return [_normalize_for_bson(x) for x in v]
    if isinstance(v, dict):
        return {k: _normalize_for_bson(x) for k, x in v.items()}
    return v

def mongo_upsert_card(col, pharmacy_id: int, medicament_id: int, pharmacy_name: str,
                      attrs: Dict[str, Any], price: Optional[float], stock: int):
    key = {"pharmacyId": int(pharmacy_id), "medicamentId": int(medicament_id)}
    doc = {
        "pharmacyName": pharmacy_name,
        **attrs,
        "price": price if price is not None else None,
        "stockQty": int(stock),
        "updatedAt": datetime.now(timezone.utc),
    }
    doc = _normalize_for_bson(doc)  # <-- критично: конвертируем date -> datetime
    col.update_one(key, {"$set": doc}, upsert=True)

def mongo_delete_card(col, pharmacy_id: int, medicament_id: int):
    col.delete_one({"pharmacyId": int(pharmacy_id), "medicamentId": int(medicament_id)})

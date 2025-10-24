from pathlib import Path
from typing import Any, Dict
import psycopg2.extras

from app.pg import pg_conn
from app.utils import die, load_yaml
from app.resolvers import resolve_one, resolve_or_create_uom
from app.mongo import mongo_coll_safe, has_mongo
from app.domain import (
    fetch_medicament_attrs, calc_stock_for_pair, get_sale_price,
    fetch_pharmacy_name, mongo_upsert_card
)

def apply_medicament(path: Path, data: Dict[str, Any], out_json: bool) -> Dict[str, Any]:
    res = {"file": str(path), "table": "medicament"}
    with pg_conn() as conn:
        with conn.cursor() as cur:
            name = data.get("name")
            if not name:
                die(f"{path}: 'name' обязателен для medicament")

            dosage_form_id = data.get("dosage_form_id")
            if not dosage_form_id:
                df_name = data.get("dosage_form")
                if not df_name:
                    die(f"{path}: 'dosage_form' или 'dosage_form_id' обязателен для medicament")
                dosage_form_id = resolve_one(cur, "dosage_form", "name", df_name)
            else:
                dosage_form_id = int(dosage_form_id)

            active_substance_id = data.get("active_substance_id") or resolve_one(
                cur, "active_substance", "name", data.get("active_substance")
            )

            dosage_uom_id = data.get("dosage_uom_id")
            if not dosage_uom_id and data.get("dosage_uom"):
                dosage_uom_id = resolve_or_create_uom(cur, data["dosage_uom"])

            min_age = data.get("min_age")
            dosage_amount = data.get("dosage_amount")
            state_reg_date = data.get("state_reg_date")
            state_reg_number = data.get("state_reg_number")
            indication = data.get("indication")

            cur.execute("""
                insert into medicament
                  (name, dosage_form_id, min_age_years, active_substance_id,
                   state_reg_date, state_reg_number, dosage_amount, dosage_uom_id, indication)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                returning id
            """, (
                name, dosage_form_id, min_age, active_substance_id,
                state_reg_date, state_reg_number, dosage_amount, dosage_uom_id, indication
            ))
            medicament_id = int(cur.fetchone()[0])

            purposes = data.get("purposes") or []
            if purposes:
                vals = []
                for p in purposes:
                    pid = p if isinstance(p, int) else resolve_one(cur, "purpose", "name", p)
                    vals.append((medicament_id, pid))
                psycopg2.extras.execute_values(
                    cur,
                    "insert into medicament_purpose (medicament_id, purpose_id) values %s on conflict do nothing",
                    vals
                )

        # COMMIT здесь (контекстный менеджер pg_conn)
    # ===== write-through после COMMIT =====
    with pg_conn() as c2:  # новый read-коннект
        with c2.cursor() as cur2:
            cur2.execute("""
                with pu as (
                  select p.pharmacy_id, sum(pi.qty)::bigint qty_in
                  from purchase_item pi join purchase p on p.id = pi.purchase_id
                  where pi.medicament_id = %s group by 1
                ), sa as (
                  select s.pharmacy_id, sum(si.qty)::bigint qty_out
                  from sale_item si join sale s on s.id = si.sale_id
                  where si.medicament_id = %s group by 1
                )
                select coalesce(pu.pharmacy_id, sa.pharmacy_id) as pharmacy_id,
                       coalesce(pu.qty_in,0) - coalesce(sa.qty_out,0) as stock_qty
                from pu full join sa using (pharmacy_id)
                where coalesce(pu.qty_in,0) - coalesce(sa.qty_out,0) > 0
            """, (medicament_id, medicament_id))
            rows = cur2.fetchall()
            attrs = fetch_medicament_attrs(cur2, medicament_id)

    mc, col = mongo_coll_safe()
    upserts = 0
    if has_mongo(mc, col):
        try:
            with pg_conn() as c3:
                with c3.cursor() as cur3:
                    for (pharmacy_id, stock_qty) in rows:
                        price = get_sale_price(cur3, pharmacy_id, medicament_id)
                        if price is None:
                            continue  # витрина чистая без цены
                        ph_name = fetch_pharmacy_name(cur3, pharmacy_id)
                        mongo_upsert_card(col, pharmacy_id, medicament_id, ph_name, attrs, price, stock_qty)
                        upserts += 1
        finally:
            mc.close()

    res.update({"result": "created", "id": medicament_id, "mongo_upserts": upserts})
    print(f"[OK] medicament '{name}' -> id={medicament_id}, mongo upserts={upserts}")
    if out_json:
        import json; print(json.dumps(res, ensure_ascii=False))
    return res

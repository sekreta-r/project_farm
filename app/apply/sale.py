from pathlib import Path
from typing import Any, Dict, List, Tuple
import psycopg2.extras

from app.pg import pg_conn
from app.utils import die, parse_when
from app.resolvers import resolve_one
from app.mongo import mongo_coll_safe, has_mongo
from app.domain import (
    calc_stock_for_pair, fetch_medicament_attrs, fetch_pharmacy_name,
    get_sale_price, mongo_upsert_card, mongo_delete_card
)

def apply_sale(path: Path, data: Dict[str, Any], out_json: bool) -> Dict[str, Any]:
    res = {"file": str(path), "table": "sale"}
    with pg_conn() as conn:
        with conn.cursor() as cur:
            doc_no = data.get("doc_no")
            if not doc_no:
                die(f"{path}: 'doc_no' обязателен для sale")
            cur.execute("select id from sale where doc_no=%s", (doc_no,))
            ex = cur.fetchone()
            if ex:
                res.update({"result": "exists", "id": int(ex[0])})
                print(f"[SKIP] sale {doc_no} уже существует (id={ex[0]})")
                if out_json:
                    import json; print(json.dumps(res, ensure_ascii=False))
                return res

            pharmacy_id = data.get("pharmacy_id") or resolve_one(cur, "pharmacy", "name", data.get("pharmacy"))
            pharmacist_id = data.get("pharmacist_id") or resolve_one(cur, "pharmacist", "full_name", data.get("pharmacist"))
            doc_date = parse_when(data.get("doc_date"))

            cur.execute("""
                insert into sale (doc_date, doc_no, pharmacy_id, pharmacist_id)
                values (%s,%s,%s,%s) returning id
            """, (doc_date, doc_no, pharmacy_id, pharmacist_id))
            sale_id = int(cur.fetchone()[0])

            items = data.get("items") or []
            if not items:
                die(f"{path}: sale.items пустой")
            vals: List[Tuple[int,int,int,float]] = []
            for it in items:
                med_id = it.get("medicament_id") or resolve_one(cur, "medicament", "name", it.get("medicament"))
                qty = int(it.get("qty") or 0)
                if qty <= 0:
                    die(f"{path}: некорректный qty в позиции {it}")
                cur.execute("""
                    select sale_price::numeric from pricing_current
                    where medicament_id=%s and pharmacy_id=%s
                """, (med_id, pharmacy_id))
                r = cur.fetchone()
                if not r or r[0] is None:
                    die(f"{path}: нет установленной цены для аптеки id={pharmacy_id}, medicament id={med_id}")
                price = float(r[0])
                vals.append((sale_id, med_id, qty, price))
            psycopg2.extras.execute_values(
                cur,
                "insert into sale_item (sale_id, medicament_id, qty, price) values %s",
                vals
            )

    # ===== write-through после COMMIT =====
    mc, col = mongo_coll_safe()
    upserts = 0
    deletes = 0
    if has_mongo(mc, col):
        try:
            with pg_conn() as conn2:
                with conn2.cursor() as cur2:
                    for (_, med_id, _, _) in vals:
                        stock = calc_stock_for_pair(cur2, pharmacy_id, med_id)
                        if stock > 0:
                            attrs = fetch_medicament_attrs(cur2, med_id)
                            ph_name = fetch_pharmacy_name(cur2, pharmacy_id)
                            price = get_sale_price(cur2, pharmacy_id, med_id)
                            if price is None:
                                # теоретически не должно случиться, но на всякий случай:
                                deletes += 1
                                mongo_delete_card(col, pharmacy_id, med_id)
                                continue
                            mongo_upsert_card(col, pharmacy_id, med_id, ph_name, attrs, price, stock)
                            upserts += 1
                        else:
                            mongo_delete_card(col, pharmacy_id, med_id)
                            deletes += 1
        finally:
            mc.close()

    res.update({"result": "created", "id": sale_id, "mongo_upserts": upserts, "mongo_deletes": deletes})
    print(f"[OK] sale {doc_no} -> id={sale_id}, mongo upserts={upserts}, deletes={deletes}")
    if out_json:
        import json; print(json.dumps(res, ensure_ascii=False))
    return res

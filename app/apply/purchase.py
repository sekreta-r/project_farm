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
from app.config import DEFAULT_MARKUP_PCT

def apply_purchase(path: Path, data: Dict[str, Any], out_json: bool) -> Dict[str, Any]:
    res = {"file": str(path), "table": "purchase"}
    with pg_conn() as conn:
        with conn.cursor() as cur:
            doc_no = data.get("doc_no")
            if not doc_no:
                die(f"{path}: 'doc_no' обязателен для purchase")
            cur.execute("select id from purchase where doc_no=%s", (doc_no,))
            ex = cur.fetchone()
            if ex:
                res.update({"result": "exists", "id": int(ex[0])})
                print(f"[SKIP] purchase {doc_no} уже существует (id={ex[0]})")
                if out_json:
                    import json; print(json.dumps(res, ensure_ascii=False))
                return res

            pharmacy_id = data.get("pharmacy_id") or resolve_one(cur, "pharmacy", "name", data.get("pharmacy"))
            pharmacist_id = data.get("pharmacist_id") or resolve_one(cur, "pharmacist", "full_name", data.get("pharmacist"))
            supplier_id = data.get("supplier_id") or resolve_one(cur, "supplier", "name", data.get("supplier"))
            doc_date = parse_when(data.get("doc_date"))

            cur.execute("""
                insert into purchase (doc_date, doc_no, pharmacy_id, pharmacist_id, supplier_id)
                values (%s,%s,%s,%s,%s) returning id
            """, (doc_date, doc_no, pharmacy_id, pharmacist_id, supplier_id))
            purchase_id = int(cur.fetchone()[0])

            items = data.get("items") or []
            if not items:
                die(f"{path}: purchase.items пустой")
            vals: List[Tuple[int,int,int,float]] = []
            for it in items:
                med_id = it.get("medicament_id") or resolve_one(cur, "medicament", "name", it.get("medicament"))
                qty = int(it.get("qty") or 0)
                cost = float(it.get("cost") if it.get("cost") is not None else -1)
                if qty <= 0 or cost < 0:
                    die(f"{path}: некорректные qty/cost в позиции {it}")
                vals.append((purchase_id, med_id, qty, cost))
            psycopg2.extras.execute_values(
                cur,
                "insert into purchase_item (purchase_id, medicament_id, qty, cost) values %s",
                vals
            )

            seen_pairs = set()
            for (_, med_id, _, cost) in vals:
                pair = (pharmacy_id, med_id)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                base_cost = cost
                markup = DEFAULT_MARKUP_PCT
                sale_price = round(base_cost * (1 + markup / 100.0), 2)
                cur.execute("""
                    insert into pricing_current (medicament_id, pharmacy_id, base_cost, markup_pct, sale_price, updated_at)
                    values (%s,%s,%s,%s,%s, now())
                    on conflict (medicament_id, pharmacy_id)
                    do update set base_cost=excluded.base_cost,
                                  markup_pct=excluded.markup_pct,
                                  sale_price=excluded.sale_price,
                                  updated_at=now()
                """, (med_id, pharmacy_id, base_cost, markup, sale_price))

    # ===== write-through после COMMIT =====
    mc, col = mongo_coll_safe()
    upserts = 0
    if has_mongo(mc, col):
        try:
            with pg_conn() as conn2:
                with conn2.cursor() as cur2:
                    for (_, med_id, _, _) in vals:
                        stock = calc_stock_for_pair(cur2, pharmacy_id, med_id)
                        attrs = fetch_medicament_attrs(cur2, med_id)
                        ph_name = fetch_pharmacy_name(cur2, pharmacy_id)
                        price = get_sale_price(cur2, pharmacy_id, med_id)
                        if stock > 0 and price is not None:
                            mongo_upsert_card(col, pharmacy_id, med_id, ph_name, attrs, price, stock)
                            upserts += 1
                        else:
                            mongo_delete_card(col, pharmacy_id, med_id)
        finally:
            mc.close()

    res.update({"result": "created", "id": purchase_id, "mongo_upserts": upserts})
    print(f"[OK] purchase {doc_no} -> id={purchase_id}, mongo upserts={upserts}")
    if out_json:
        import json; print(json.dumps(res, ensure_ascii=False))
    return res

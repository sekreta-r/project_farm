#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Применение YAML-манифестов: medicament, purchase, sale (Create, write-through).
PG = источник истины, Mongo = витрина (write-through после COMMIT PG).

Команды:
  - apply <file.yaml>
  - apply-dir <folder>

Зависимости: psycopg2-binary, pymongo, python-dotenv, PyYAML
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone, date
from pathlib import Path
from typing import Dict, Any, List, Optional
from urllib.parse import quote_plus

import yaml
from dotenv import load_dotenv, find_dotenv

import psycopg2
import psycopg2.extras
from psycopg2 import sql

from pymongo import MongoClient
from pymongo.errors import PyMongoError

# ====================== ENV ======================
load_dotenv(find_dotenv(), override=True)

# --- PG ---
PG_DSN = dict(
    host=os.getenv("PG_HOST", "localhost"),
    port=int(os.getenv("PG_PORT", "5433")),
    user=os.getenv("PG_USER", "liza_sek"),
    password=os.getenv("PG_PASSWORD", "12345"),
    dbname=os.getenv("PG_DATABASE", "liza_sek"),
)
PG_SCHEMAS = [s.strip() for s in os.getenv("PG_SCHEMAS", "farm_project,public").split(",") if s.strip()]

# --- Mongo (auth) ---
MONGO_USER = os.getenv("MONGO_USER")
MONGO_PASS = os.getenv("MONGO_PASS")
MONGO_HOST = os.getenv("MONGO_HOST", "127.0.0.1")
MONGO_PORT = os.getenv("MONGO_PORT", "27018")
MONGO_AUTH_DB = os.getenv("MONGO_AUTH_DB", "admin")
MONGO_DB = os.getenv("MONGO_DB", "farm_vitrine")
# Поддержим оба названия переменной для коллекции
MONGO_COLLECTION = os.getenv("MONGO_COLLECTION") or os.getenv("MONGO_COLL", "catalogItems")

DEFAULT_MARKUP_PCT = float(os.getenv("DEFAULT_MARKUP_PCT", "15.0"))

# ====================== UTILS ======================
def die(msg: str, code: int = 2):
    print(f"[ERR] {msg}", file=sys.stderr)
    sys.exit(code)

def pg_conn():
    conn = psycopg2.connect(**PG_DSN)
    conn.autocommit = False
    with conn.cursor() as cur:
        cur.execute(sql.SQL("set search_path to {};").format(
            sql.SQL(", ").join(map(sql.Identifier, PG_SCHEMAS))
        ))
    return conn

def _build_mongo_uri() -> Optional[str]:
    if not (MONGO_USER and MONGO_PASS):
        return None
    return f"mongodb://{MONGO_USER}:{quote_plus(MONGO_PASS)}@{MONGO_HOST}:{MONGO_PORT}/?authSource={MONGO_AUTH_DB}"

def _ensure_indexes(col):
    # читаем существующие индексы: {name: {'key': [('field', dir), ...], 'unique': bool, ...}}
    existing = col.index_information()

    def has_index(keys, unique=False):
        for info in existing.values():
            if info.get("key") == keys and bool(info.get("unique", False)) == bool(unique):
                return True
        return False

    # 1) составной уникальный индекс на аптеку+препарат
    keys_uq = [("pharmacyId", 1), ("medicamentId", 1)]
    if not has_index(keys_uq, unique=True):
        try:
            # ставим имя, которое уже используется в БД, чтобы не конфликтовать
            col.create_index(keys_uq, name="uq_pharmacy_medicament", unique=True)
        except PyMongoError as e:
            # Если индекс уже есть, но с другим именем — игнорируем конфликт (code 85)
            if getattr(e, "details", {}).get("code") != 85:
                raise

    # 2) простые индексы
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
        mc = MongoClient(
            uri,
            serverSelectionTimeoutMS=5000,
            connectTimeoutMS=20000,
            socketTimeoutMS=20000,
        )
        mc.admin.command("ping")
        db = mc[MONGO_DB]
        col = db[MONGO_COLLECTION]
        _ensure_indexes(col)  # безопасно создаём индексы
        return mc, col
    except PyMongoError as e:
        print(f"[WARN] Mongo недоступен ({e}). Пропускаем write-through.", file=sys.stderr)
        return None, None

def has_mongo(mc, col) -> bool:
    return (mc is not None) and (col is not None)

def load_yaml(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        die(f"Файл {path} не является YAML-объектом верхнего уровня (ожидается mapping).")
    return data

def is_date_like(v: Any) -> bool:
    return isinstance(v, (datetime, date)) or (isinstance(v, str) and len(v) >= 10)

def parse_when(s: Optional[str]) -> datetime:
    if not s:
        return datetime.now(timezone.utc)
    try:
        if "T" in s or s.endswith("Z"):
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        elif " " in s:
            dt = datetime.strptime(s, "%Y-%m-%d %H:%M")
        else:
            dt = datetime.strptime(s, "%Y-%m-%d")
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception as e:
        die(f"Неверный формат даты/времени: '{s}': {e}")

# ============ RESOLVE (имя -> id) с однозначностью ============
def resolve_one(cur, table: str, field: str, value: Any, id_field: str = "id") -> int:
    if value is None:
        die(f"Отсутствует обязательное поле для {table}.{field}")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isdigit():
        return int(value)

    query = sql.SQL("select {id} from {tbl} where {f} = %s").format(
        id=sql.Identifier(id_field),
        tbl=sql.Identifier(table),
        f=sql.Identifier(field)
    )
    cur.execute(query, (value,))
    rows = cur.fetchall()
    if not rows:
        die(f"Не найдено '{value}' в {table}.{field}")
    if len(rows) > 1:
        die(f"Неоднозначно '{value}' в {table}.{field}: найдено {len(rows)} записей")
    return int(rows[0][0])

# ---- UOM resolver (name/symbol -> id; auto-create если не найден) ----
COMMON_UOM_MAP = {
    "мг": "миллиграмм",
    "г": "грамм",
    "мл": "миллилитр",
    "mg": "миллиграмм",
    "g": "грамм",
    "ml": "миллилитр",
}

def resolve_or_create_uom(cur, value: Any) -> int:
    if value is None:
        die("Отсутствует обязательное поле dosage_uom / dosage_uom_id")

    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        return int(value)

    uom_val = str(value).strip()

    cur.execute("select id from uom where name = %s", (uom_val,))
    r = cur.fetchone()
    if r:
        return int(r[0])

    cur.execute("select id from uom where symbol = %s", (uom_val,))
    r = cur.fetchone()
    if r:
        return int(r[0])

    normalized_name = COMMON_UOM_MAP.get(uom_val, uom_val)
    normalized_symbol = uom_val

    print(f"[INFO] uom '{uom_val}' не найден — создаём: name='{normalized_name}', symbol='{normalized_symbol}'")
    try:
        cur.execute(
            "insert into uom (name, symbol) values (%s, %s) returning id",
            (normalized_name, normalized_symbol)
        )
        return int(cur.fetchone()[0])
    except Exception:
        cur.execute("select id from uom where name=%s or symbol=%s limit 1",
                    (normalized_name, normalized_symbol))
        r = cur.fetchone()
        if r:
            return int(r[0])
        raise

# ============ DOMAIN HELPERS ============
def calc_stock_for_pair(cur, pharmacy_id: int, medicament_id: int) -> int:
    cur.execute("""
        with pu as (
          select sum(pi.qty)::bigint as qty_in
          from purchase_item pi
          join purchase p on p.id = pi.purchase_id
          where p.pharmacy_id = %s and pi.medicament_id = %s
        ),
        sa as (
          select sum(si.qty)::bigint as qty_out
          from sale_item si
          join sale s on s.id = si.sale_id
          where s.pharmacy_id = %s and si.medicament_id = %s
        )
        select coalesce((select qty_in from pu),0) - coalesce((select qty_out from sa),0) as stock_qty
    """, (pharmacy_id, medicament_id, pharmacy_id, medicament_id))
    r = cur.fetchone()
    return int(r[0] or 0)

def get_sale_price(cur, pharmacy_id: int, medicament_id: int) -> Optional[float]:
    cur.execute("""
        select sale_price::numeric
        from pricing_current
        where medicament_id = %s and pharmacy_id = %s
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
        select m.name as medicament_name,
               df.name as dosage_form,
               m.dosage_amount,
               u.symbol as dosage_uom,
               asub.name as active_substance,
               coalesce(mp.purposes,'') as purposes,
               m.indication,
               m.min_age_years,
               m.state_reg_number,
               m.state_reg_date
        from medicament m
        left join dosage_form df on df.id = m.dosage_form_id
        left join uom u on u.id = m.dosage_uom_id
        left join active_substance asub on asub.id = m.active_substance_id
        left join mp on mp.medicament_id = m.id
        where m.id = %s
    """, (medicament_id, medicament_id))
    row = cur.fetchone()
    if not row:
        die(f"Медикамент id={medicament_id} не найден для атрибутов")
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
        "stateRegDate": reg_date,
    }

def fetch_pharmacy_name(cur, pharmacy_id: int) -> str:
    cur.execute("select name from pharmacy where id=%s", (pharmacy_id,))
    r = cur.fetchone()
    return r[0] if r else f"#{pharmacy_id}"

# ============ MONGO UPSERT / DELETE ============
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
    col.update_one(key, {"$set": doc}, upsert=True)

def mongo_delete_card(col, pharmacy_id: int, medicament_id: int):
    col.delete_one({"pharmacyId": int(pharmacy_id), "medicamentId": int(medicament_id)})

# ============ APPLY HANDЛERS ============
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

        conn.commit()

        # write-through после коммита
        with conn.cursor() as cur:
            cur.execute("""
                with pu as (
                  select p.pharmacy_id, sum(pi.qty)::bigint qty_in
                  from purchase_item pi join purchase p on p.id = pi.purchase_id
                  where pi.medicament_id = %s
                  group by 1
                ), sa as (
                  select s.pharmacy_id, sum(si.qty)::bigint qty_out
                  from sale_item si join sale s on s.id = si.sale_id
                  where si.medicament_id = %s
                  group by 1
                ),
                stock as (
                  select coalesce(pu.pharmacy_id, sa.pharmacy_id) as pharmacy_id,
                         coalesce(pu.qty_in,0) - coalesce(sa.qty_out,0) as stock_qty
                  from pu full join sa using (pharmacy_id)
                )
                select pharmacy_id, stock_qty
                from stock
                where stock_qty > 0
            """, (medicament_id, medicament_id))
            rows = cur.fetchall()

            attrs = fetch_medicament_attrs(cur, medicament_id)

        mc, col = mongo_coll_safe()
        upserts = 0
        if has_mongo(mc, col):
            try:
                with pg_conn() as c2:
                    with c2.cursor() as cur2:
                        for (pharmacy_id, stock_qty) in rows:
                            price = get_sale_price(cur2, pharmacy_id, medicament_id)
                            ph_name = fetch_pharmacy_name(cur2, pharmacy_id)
                            mongo_upsert_card(col, pharmacy_id, medicament_id, ph_name, attrs, price, stock_qty)
                            upserts += 1
            finally:
                mc.close()
        else:
            print("[WARN] Пропускаем write-through в Mongo (нет соединения).", file=sys.stderr)

    res.update({"result": "created", "id": medicament_id, "mongo_upserts": upserts})
    print(f"[OK] medicament '{name}' -> id={medicament_id}, mongo upserts={upserts}")
    if out_json:
        print(json.dumps(res, ensure_ascii=False))
    return res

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
                    print(json.dumps(res, ensure_ascii=False))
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
            vals = []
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

        conn.commit()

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
                            if stock > 0:
                                mongo_upsert_card(col, pharmacy_id, med_id, ph_name, attrs, price, stock)
                                upserts += 1
                            else:
                                mongo_delete_card(col, pharmacy_id, med_id)
            finally:
                mc.close()
        else:
            print("[WARN] Пропускаем write-through в Mongo (нет соединения).", file=sys.stderr)

    res.update({"result": "created", "id": purchase_id, "mongo_upserts": upserts})
    print(f"[OK] purchase {doc_no} -> id={purchase_id}, mongo upserts={upserts}")
    if out_json:
        print(json.dumps(res, ensure_ascii=False))
    return res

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
                    print(json.dumps(res, ensure_ascii=False))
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
            vals = []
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

        conn.commit()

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
                                mongo_upsert_card(col, pharmacy_id, med_id, ph_name, attrs, price, stock)
                                upserts += 1
                            else:
                                mongo_delete_card(col, pharmacy_id, med_id)
                                deletes += 1
            finally:
                mc.close()
        else:
            print("[WARN] Пропускаем write-through в Mongo (нет соединения).", file=sys.stderr)

    res.update({"result": "created", "id": sale_id, "mongo_upserts": upserts, "mongo_deletes": deletes})
    print(f"[OK] sale {doc_no} -> id={sale_id}, mongo upserts={upserts}, deletes={deletes}")
    if out_json:
        print(json.dumps(res, ensure_ascii=False))
    return res

# ============ APPLY / APPLY-DIR ============
def apply_file(path: Path, out_json: bool = False) -> Dict[str, Any]:
    data = load_yaml(path)
    table = data.get("table")
    if table not in ("medicament", "purchase", "sale"):
        die(f"{path}: неизвестный 'table': {table}. Ожидается medicament|purchase|sale.")
    if table == "medicament":
        return apply_medicament(path, data, out_json)
    if table == "purchase":
        return apply_purchase(path, data, out_json)
    if table == "sale":
        return apply_sale(path, data, out_json)
    assert False

def iter_yaml_files(folder: Path) -> List[Path]:
    files = []
    for p in folder.rglob("*"):
        if p.is_file() and p.suffix.lower() in (".yml", ".yaml"):
            files.append(p)
    files.sort(key=lambda p: str(p.relative_to(folder)))
    return files

def main():
    parser = argparse.ArgumentParser(description="YAML-манифесты: medicament / purchase / sale (Create, write-through).")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_apply = sub.add_parser("apply", help="Применить один YAML-манифест")
    p_apply.add_argument("file", type=str, help="Путь к .yaml/.yml")
    p_apply.add_argument("--json", action="store_true", help="Печатать JSON-результат")

    p_dir = sub.add_parser("apply-dir", help="Применить все YAML в папке (рекурсивно)")
    p_dir.add_argument("folder", type=str, help="Путь к папке с манифестами")
    p_dir.add_argument("--json", action="store_true", help="Печатать JSON-результаты")
    p_dir.add_argument("--continue-on-error", action="store_true", help="Не останавливать прогон при ошибке")

    args = parser.parse_args()

    if args.cmd == "apply":
        path = Path(args.file).resolve()
        if not path.exists():
            die(f"Файл не найден: {path}")
        apply_file(path, out_json=args.json)

    elif args.cmd == "apply-dir":
        folder = Path(args.folder).resolve()
        if not folder.exists() or not folder.is_dir():
            die(f"Папка не найдена: {folder}")
        results = []
        for p in iter_yaml_files(folder):
            print(f"\n[APPLY] {p.relative_to(folder)}")
            try:
                res = apply_file(p, out_json=args.json)
                results.append({"file": str(p), "ok": True, "res": res})
            except SystemExit as e:
                results.append({"file": str(p), "ok": False, "code": int(e.code)})
                if not args.continue_on_error:
                    break
            except Exception as e:
                print(f"[ERR] Неожиданная ошибка на {p}: {e}", file=sys.stderr)
                results.append({"file": str(p), "ok": False, "err": str(e)})
                if not args.continue_on_error:
                    break
        if args.json:
            print(json.dumps(results, ensure_ascii=False))

if __name__ == "__main__":
    main()

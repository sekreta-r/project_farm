#!/usr/bin/env python3
import os
import sys
from datetime import datetime, timezone, date
from urllib.parse import quote_plus

import psycopg2
import psycopg2.extras
from psycopg2 import sql
from pymongo import MongoClient, UpdateOne
from pymongo.errors import PyMongoError
from bson.codec_options import CodecOptions, TypeRegistry, TypeEncoder
from dotenv import load_dotenv, find_dotenv
from pymongo.errors import BulkWriteError, OperationFailure


# ---------------- .env ----------------
load_dotenv(find_dotenv(), override=True)

# --- PG ---
PG_DSN = dict(
    host=os.getenv("PG_HOST", "localhost"),
    port=int(os.getenv("PG_PORT", "5433")),
    user=os.getenv("PG_USER", "liza_sek"),
    password=os.getenv("PG_PASSWORD", "12345"),
    dbname=os.getenv("PG_DATABASE", "liza_sek"),
)
# схемы, в которых работает скрипт (важно для search_path)
PG_SCHEMAS = [s.strip() for s in os.getenv("PG_SCHEMAS", "farm_project,public").split(",") if s.strip()]

# --- Mongo ---
MONGO_USER = os.getenv("MONGO_USER")
MONGO_PASS = os.getenv("MONGO_PASS")
MONGO_HOST = os.getenv("MONGO_HOST", "127.0.0.1")
MONGO_PORT = os.getenv("MONGO_PORT", "27018")
MONGO_AUTH_DB = os.getenv("MONGO_AUTH_DB", "admin")
MONGO_DB = os.getenv("MONGO_DB", "farm_vitrine")
MONGO_COLLECTION = os.getenv("MONGO_COLLECTION", "catalogItems")

# --- Variant C: encoder for datetime.date -> UTC datetime ---
class DateEncoder(TypeEncoder):
    python_type = date
    def transform_python(self, value: date):
        # сохраняем «чистую» дату как полночь UTC
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)

_type_registry = TypeRegistry([DateEncoder()])
_codec_options = CodecOptions(tz_aware=True, type_registry=_type_registry)

# ---------------- SQL DEMO DATA ----------------
DEMO_SQL = r"""
set search_path to farm_project, public;

-- 1) Справочники
insert into active_substance (name) values
  ('Ибупрофен'), ('Парацетамол'), ('Ацикловир')
on conflict do nothing;

insert into dosage_form (name) values
  ('таблетки'), ('мазь'), ('раствор')
on conflict do nothing;

insert into uom (name, symbol) values
  ('миллиграмм', 'мг'), ('грамм', 'г'), ('миллилитр', 'мл')
on conflict do nothing;

insert into purpose (name) values
  ('головная боль'), ('жаропонижающее'), ('противовирусное')
on conflict do nothing;

insert into address_kind (name) values
  ('Фактический'), ('Юридический')
on conflict do nothing;

-- 2) Организации и сотрудники
insert into pharmacy (name, comment) values
  ('Аптека №1 (Химки)', 'Филиал в Химках'),
  ('Аптека №2 (Санкт-Петербург)', 'Филиал в СПб')
on conflict do nothing;

insert into pharmacy_address
  (pharmacy_id, address_kind_id, country, region, city, street, building, room, postal_code, full_text, is_primary)
values
  (
    (select id from pharmacy where name = 'Аптека №1 (Химки)' order by id limit 1),
    (select id from address_kind where name = 'Фактический' order by id limit 1),
    'Россия','Московская область','Химки','Ленинградская','10','оф.203','141400',
    '141400, МО, г. Химки, ул. Ленинградская, д.10, оф.203', true
  ),
  (
    (select id from pharmacy where name = 'Аптека №2 (Санкт-Петербург)' order by id limit 1),
    (select id from address_kind where name = 'Фактический' order by id limit 1),
    'Россия','Санкт-Петербург','Санкт-Петербург','Невский проспект','1',null,'190000',
    '190000, г. Санкт-Петербург, Невский пр-т, д.1', true
  )
on conflict do nothing;

insert into supplier (name, tax_id, email) values
  ('ООО МедСнаб', '7701234567', 'info@medsnab.ru'),
  ('АО ФармаТрейд', '7812345678', 'sales@pharmatrade.ru')
on conflict do nothing;

insert into pharmacist (full_name, position, email, hire_date, is_active) values
  ('Иванова Анна Петровна', 'провизор', 'anna.ivanova@pharmacy.local', '2023-03-15', true),
  ('Петров Сергей Николаевич', 'фармацевт', 'sergey.petrov@pharmacy.local', '2024-05-10', true)
on conflict do nothing;

-- 3) Номенклатура
insert into medicament
  (name, dosage_form_id, min_age_years, active_substance_id, state_reg_date, state_reg_number,
   dosage_amount, dosage_uom_id, indication)
values
  ('Ибупрофен 200 мг',
   (select id from dosage_form where name='таблетки' order by id limit 1),
   12,
   (select id from active_substance where name='Ибупрофен' order by id limit 1),
   '2020-01-15','RU-IBU-200-TAB',
   200,(select id from uom where symbol='мг' order by id limit 1),
   'Головная, мигрень, зубная, альгодисменорея, невралгия, боли в спине/мышечные/суставные (в т.ч. ревматические); лихорадка при гриппе и простуде; симптоматическая терапия боли и воспаления.')
on conflict do nothing;

insert into medicament
  (name, dosage_form_id, min_age_years, active_substance_id, state_reg_date, state_reg_number,
   dosage_amount, dosage_uom_id, indication)
values
  ('Парацетамол 500 мг',
   (select id from dosage_form where name='таблетки' order by id limit 1),
   12,
   (select id from active_substance where name='Парацетамол' order by id limit 1),
   '2019-10-10','RU-PAR-500-TAB',
   500,(select id from uom where symbol='мг' order by id limit 1),
   'Препарат применяют в качестве: - жаропонижающего средства при респираторных инфекциях, включая «простуду» и грипп, сопровождающихся повышением температуры, а также после вакцинации; - обезболивающего средства при болевом синдроме слабой и умеренной выраженности: при головной боли, мигрени, боли в мышцах, дисменорее (болезненные менструации), боли в горле, скелетно-мышечной боли, зубной боли, в том числе после удаления зубов и прочих стоматологических процедур, ушной боли при отите, при остеоартрите.')
on conflict do nothing;

insert into medicament
  (name, dosage_form_id, min_age_years, active_substance_id, state_reg_date, state_reg_number,
   dosage_amount, dosage_uom_id, indication)
values
  ('Ацикловир мазь 5 г',
   (select id from dosage_form where name='мазь' order by id limit 1),
   3,
   (select id from active_substance where name='Ацикловир' order by id limit 1),
   '2018-05-20','RU-ACV-OINT-5',
   5,(select id from uom where symbol='г' order by id limit 1),
   'Инфекции кожи, вызванные вирусом Herpes simplex типов 1 и 2, в т. ч. герпес губ.')
on conflict do nothing;

insert into medicament_purpose (medicament_id, purpose_id)
select m.id, p.id
from (values
        ('Ибупрофен 200 мг','головная боль'),
        ('Ибупрофен 200 мг','жаропонижающее'),
        ('Парацетамол 500 мг','головная боль'),
        ('Парацетамол 500 мг','жаропонижающее'),
        ('Ацикловир мазь 5 г','противовирусное')
     ) t(med_name, purp_name)
join medicament m on m.name = t.med_name
join purpose    p on p.name = t.purp_name
on conflict do nothing;

-- 4) Цены
insert into pricing_current (medicament_id, pharmacy_id, base_cost, markup_pct, sale_price, created_at, updated_at)
select m.id, ph.id, pc.base_cost, pc.markup_pct, round(pc.base_cost*(1+pc.markup_pct/100.0),2), now(), now()
from (
  values
    ('Ибупрофен 200 мг','Аптека №1 (Химки)',           90.00, 20.00),
    ('Парацетамол 500 мг','Аптека №1 (Химки)',         70.00, 20.00),
    ('Ацикловир мазь 5 г','Аптека №1 (Химки)',        160.00, 15.00),
    ('Ибупрофен 200 мг','Аптека №2 (Санкт-Петербург)', 95.00, 18.00),
    ('Парацетамол 500 мг','Аптека №2 (Санкт-Петербург)',65.00, 18.00),
    ('Ацикловир мазь 5 г','Аптека №2 (Санкт-Петербург)',170.00, 12.00)
) pc(med_name, ph_name, base_cost, markup_pct)
join medicament m on m.name = pc.med_name
join pharmacy  ph on ph.name = pc.ph_name
on conflict (medicament_id, pharmacy_id) do update
  set base_cost = excluded.base_cost,
      markup_pct = excluded.markup_pct,
      sale_price = excluded.sale_price,
      updated_at = now();

-- 5) Поступления
insert into purchase (doc_date, doc_no, pharmacy_id, pharmacist_id, supplier_id)
values (
  now() - interval '2 day', 'PR-0001',
  (select id from pharmacy   where name='Аптека №1 (Химки)' order by id limit 1),
  (select id from pharmacist where full_name='Иванова Анна Петровна' order by id limit 1),
  (select id from supplier   where name='ООО МедСнаб' order by id limit 1)
) on conflict do nothing;

insert into purchase_item (purchase_id, medicament_id, qty, cost, created_at)
select
  (select id from purchase where doc_no='PR-0001' order by id limit 1),
  m.id, v.qty, v.cost, now()
from (
  values
    ('Ибупрофен 200 мг',    100, 90.00),
    ('Парацетамол 500 мг',  150, 70.00),
    ('Ацикловир мазь 5 г',   50,160.00)
) v(name, qty, cost)
join medicament m on m.name = v.name;

insert into purchase (doc_date, doc_no, pharmacy_id, pharmacist_id, supplier_id)
values (
  now() - interval '1 day', 'PR-0002',
  (select id from pharmacy   where name='Аптека №2 (Санкт-Петербург)' order by id limit 1),
  (select id from pharmacist where full_name='Петров Сергей Николаевич' order by id limit 1),
  (select id from supplier   where name='АО ФармаТрейд' order by id limit 1)
) on conflict do nothing;

insert into purchase_item (purchase_id, medicament_id, qty, cost, created_at)
select
  (select id from purchase where doc_no='PR-0002' order by id limit 1),
  m.id, v.qty, v.cost, now()
from (
  values
    ('Ибупрофен 200 мг',     80, 95.00),
    ('Парацетамол 500 мг',  120, 65.00),
    ('Ацикловир мазь 5 г',   40,170.00)
) v(name, qty, cost)
join medicament m on m.name = v.name;

-- 6) Продажи
insert into sale (doc_date, doc_no, pharmacy_id, pharmacist_id)
values (
  now() - interval '12 hour', 'SL-0001',
  (select id from pharmacy   where name='Аптека №1 (Химки)' order by id limit 1),
  (select id from pharmacist where full_name='Иванова Анна Петровна' order by id limit 1)
) on conflict do nothing;

insert into sale_item (sale_id, medicament_id, qty, price, created_at)
select
  (select id from sale where doc_no='SL-0001' order by id limit 1),
  m.id, v.qty,
  (select sale_price from pricing_current pc
     where pc.medicament_id = m.id
       and pc.pharmacy_id   = (select id from pharmacy where name='Аптека №1 (Химки)' order by id limit 1)),
  now()
from (
  values
    ('Ибупрофен 200 мг',    12),
    ('Парацетамол 500 мг',  20),
    ('Ацикловир мазь 5 г',   5)
) v(name, qty)
join medicament m on m.name = v.name;

insert into sale (doc_date, doc_no, pharmacy_id, pharmacist_id)
values (
  now() - interval '6 hour', 'SL-0002',
  (select id from pharmacy   where name='Аптека №2 (Санкт-Петербург)' order by id limit 1),
  (select id from pharmacist where full_name='Петров Сергей Николаевич' order by id limit 1)
) on conflict do nothing;

insert into sale_item (sale_id, medicament_id, qty, price, created_at)
select
  (select id from sale where doc_no='SL-0002' order by id limit 1),
  m.id, v.qty,
  (select sale_price from pricing_current pc
     where pc.medicament_id = m.id
       and pc.pharmacy_id   = (select id from pharmacy where name='Аптека №2 (Санкт-Петербург)' order by id limit 1)),
  now()
from (
  values
    ('Ибупрофен 200 мг',     8),
    ('Парацетамол 500 мг',  15),
    ('Ацикловир мазь 5 г',   4)
) v(name, qty)
join medicament m on m.name = v.name;
"""

CATALOG_KEYS_SQL = """
WITH pu AS (
  SELECT p.pharmacy_id, pi.medicament_id, SUM(pi.qty) AS qty_in
  FROM purchase_item pi
  JOIN purchase p ON p.id = pi.purchase_id
  GROUP BY 1,2
),
sa AS (
  SELECT s.pharmacy_id, si.medicament_id, SUM(si.qty) AS qty_out
  FROM sale_item si
  JOIN sale s ON s.id = si.sale_id
  GROUP BY 1,2
),
stock AS (
  SELECT
    COALESCE(pu.pharmacy_id, sa.pharmacy_id) AS pharmacy_id,
    COALESCE(pu.medicament_id, sa.medicament_id) AS medicament_id,
    COALESCE(pu.qty_in,0) - COALESCE(sa.qty_out,0) AS stock_qty
  FROM pu
  FULL JOIN sa
    ON pu.pharmacy_id = sa.pharmacy_id
   AND pu.medicament_id = sa.medicament_id
)
SELECT s.pharmacy_id, s.medicament_id
FROM stock s
WHERE s.stock_qty > 0;
"""

CATALOG_ROW_SQL = """
WITH mp AS (
  SELECT mp.medicament_id, STRING_AGG(pu.name, ', ' ORDER BY pu.name) AS purposes
  FROM medicament_purpose mp
  JOIN purpose pu ON pu.id = mp.purpose_id
  GROUP BY mp.medicament_id
),
pu AS (
  SELECT p.pharmacy_id, pi.medicament_id, SUM(pi.qty)::bigint AS qty_in
  FROM purchase_item pi
  JOIN purchase p ON p.id = pi.purchase_id
  WHERE p.pharmacy_id = %(pharmacy_id)s AND pi.medicament_id = %(medicament_id)s
  GROUP BY 1,2
),
sa AS (
  SELECT s.pharmacy_id, si.medicament_id, SUM(si.qty)::bigint AS qty_out
  FROM sale_item si
  JOIN sale s ON s.id = si.sale_id
  WHERE s.pharmacy_id = %(pharmacy_id)s AND si.medicament_id = %(medicament_id)s
  GROUP BY 1,2
)
SELECT
  ph.id                    AS pharmacy_id,
  ph.name                  AS pharmacy_name,
  m.id                     AS medicament_id,
  m.name                   AS medicament_name,
  df.name                  AS dosage_form,
  m.dosage_amount,
  u.symbol                 AS dosage_uom,
  asub.name                AS active_substance,
  mp.purposes              AS purposes,
  m.indication             AS indication,
  m.min_age_years,
  m.state_reg_number,
  m.state_reg_date,
  pc.sale_price,
  COALESCE((SELECT qty_in FROM pu),0) - COALESCE((SELECT qty_out FROM sa),0) AS stock_qty
FROM pharmacy ph
JOIN medicament m           ON m.id = %(medicament_id)s
LEFT JOIN dosage_form df    ON df.id = m.dosage_form_id
LEFT JOIN uom u             ON u.id = m.dosage_uom_id
LEFT JOIN active_substance asub ON asub.id = m.active_substance_id
LEFT JOIN mp                ON mp.medicament_id = m.id
LEFT JOIN pricing_current pc
       ON pc.pharmacy_id = %(pharmacy_id)s
      AND pc.medicament_id = %(medicament_id)s
WHERE ph.id = %(pharmacy_id)s;
"""

# ---------------- helpers ----------------
def get_mongo_collection():
    if not (MONGO_USER and MONGO_PASS):
        raise SystemExit("[ERR] MONGO_USER/MONGO_PASS not set in .env")

    uri = (
        f"mongodb://{MONGO_USER}:{quote_plus(MONGO_PASS)}@{MONGO_HOST}:{MONGO_PORT}"
        f"/?authSource={MONGO_AUTH_DB}"
        # f"&directConnection=true"   # ← раскомм. при подключении к одиночному mongod
        # f"&replicaSet=..."          # ← добавь при подключении к RS
    )
    mc = MongoClient(uri, serverSelectionTimeoutMS=5000)

    # >>> DBG: явный пинг и вывод инфо о сервере/правах
    mc.admin.command("ping")
    try:
        info = mc.server_info()
        print(f"[Mongo] Connected: version={info.get('version')} git={info.get('gitVersion')}")
    except Exception as e:
        print(f"[Mongo][WARN] server_info failed: {e}")

    db = mc.get_database(MONGO_DB, codec_options=_codec_options)
    col = db.get_collection(MONGO_COLLECTION)

    # >>> DBG: кто мы и где пишем
    who = mc.get_database(MONGO_AUTH_DB).command({"connectionStatus": 1})
    user_str = who.get("authInfo", {}).get("authenticatedUsers", [])
    print(f"[Mongo] Authenticated as: {user_str}")
    print(f"[Mongo] Target namespace: {db.name}.{col.name}")

    # >>> DBG: пробная запись и удаление (проверка прав записи)
    try:
        probe_id = f"__probe__{datetime.now(timezone.utc).timestamp()}"
        col.insert_one({"_id": probe_id, "ts": datetime.now(timezone.utc)})
        col.delete_one({"_id": probe_id})
        print("[Mongo] Write permission: OK")
    except OperationFailure as e:
        print("[ERR] Mongo write permission error:", e, file=sys.stderr)
        sys.exit(4)
    except PyMongoError as e:
        print("[ERR] Mongo probe write failed:", e, file=sys.stderr)
        sys.exit(4)

    return mc, col

# ---------------- main ----------------
def main():
    # 1) Postgres: вставляем демо-данные
    with psycopg2.connect(**PG_DSN) as conn:
        with conn.cursor() as cur:
            # фиксируем search_path явно из env
            cur.execute(sql.SQL("set search_path to {};").format(
                sql.SQL(", ").join(map(sql.Identifier, PG_SCHEMAS))
            ))
            cur.execute(DEMO_SQL)
        conn.commit()
        print("[PG] Demo data inserted")

        # 2) Собираем ключи карточек
        with conn.cursor() as cur:
            cur.execute(CATALOG_KEYS_SQL)
            pairs = cur.fetchall()
        print(f"[PG] Stock-positive pairs: {len(pairs)}")

        # 3) Mongo: upsert карточек
        mc, col = get_mongo_collection()
        try:
            ops = []
            sample_card = None
            made_cards = 0
            skipped = 0
            debug_empty_limit = 10  # не засорять лог

            for ph_id, med_id in pairs:
                with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                    # 3.1 Пытаемся собрать карточку основной выборкой
                    cur.execute(CATALOG_ROW_SQL, {"pharmacy_id": ph_id, "medicament_id": med_id})
                    row = cur.fetchone()

                    if not row:
                        skipped += 1
                        if skipped <= debug_empty_limit:
                            print(f"[DBG] pair ({ph_id},{med_id}) -> row=None. Разбираем причину...")

                            # 3.2 Мини-диагностика причин пустого результата
                            #    a) существует ли аптека?
                            cur.execute("select 1 from pharmacy where id = %s", (ph_id,))
                            has_pharmacy = cur.fetchone() is not None

                            #    b) существует ли препарат?
                            cur.execute("select 1 from medicament where id = %s", (med_id,))
                            has_medicament = cur.fetchone() is not None

                            #    c) есть ли запись о цене для пары?
                            cur.execute("""
                                select sale_price
                                from pricing_current
                                where pharmacy_id = %s and medicament_id = %s
                                """, (ph_id, med_id))
                            pc = cur.fetchone()
                            has_price = pc is not None
                            price_val = None if pc is None else pc["sale_price"]

                            #    d) приход/расход и остаток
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
                                select coalesce((select qty_in from pu),0) as qty_in,
                                       coalesce((select qty_out from sa),0) as qty_out,
                                       coalesce((select qty_in from pu),0) - coalesce((select qty_out from sa),0) as stock_qty
                                """, (ph_id, med_id, ph_id, med_id))
                            q = cur.fetchone() or {"qty_in": None, "qty_out": None, "stock_qty": None}

                            print(
                                f"[DBG]  exists: pharmacy={has_pharmacy}, medicament={has_medicament}; "
                                f"price: present={has_price}, value={price_val}; "
                                f"stock: in={q['qty_in']}, out={q['qty_out']}, rest={q['stock_qty']}"
                            )

                        # пропускаем пару
                        continue

                    # если строка есть — формируем карточку
                    card = {
                        "pharmacyId": int(row["pharmacy_id"]),
                        "pharmacyName": row["pharmacy_name"],
                        "medicamentId": int(row["medicament_id"]),
                        "name": row["medicament_name"],
                        "dosageForm": row["dosage_form"],
                        "dosageAmount": float(row["dosage_amount"]) if row["dosage_amount"] is not None else None,
                        "dosageUom": row["dosage_uom"],
                        "activeSubstance": row["active_substance"],
                        "purposes": (row["purposes"].split(", ") if row["purposes"] else []),
                        "indication": row["indication"] or "",
                        "minAgeYears": row["min_age_years"],
                        "stateRegNumber": row["state_reg_number"],
                        "stateRegDate": row["state_reg_date"],  # date -> DateEncoder -> UTC midnight
                        "price": float(row["sale_price"]) if row["sale_price"] is not None else None,
                        "stockQty": int(row["stock_qty"]) if row["stock_qty"] is not None else 0,
                        "updatedAt": datetime.now(timezone.utc),
                    }
                    if sample_card is None:
                        sample_card = dict(card)

                    key = {"pharmacyId": card["pharmacyId"], "medicamentId": card["medicamentId"]}
                    doc = {k: v for k, v in card.items() if k not in ("pharmacyId", "medicamentId")}
                    ops.append(UpdateOne(key, {"$set": doc}, upsert=True))
                    made_cards += 1

            print(f"[Mongo] Pairs total: {len(pairs)}, built cards: {made_cards}, skipped: {skipped}")
            if sample_card:
                preview_keys = ["pharmacyId", "medicamentId", "name", "price", "stockQty", "stateRegDate", "dosageForm",
                                "dosageAmount"]
                print("[Mongo][DBG] Sample card preview:", {k: sample_card.get(k) for k in preview_keys})

            print(f"[Mongo] Prepared ops: {len(ops)}")
            if ops:
                try:
                    res = col.bulk_write(ops, ordered=False)
                    print("[Mongo] bulk_write result:",
                          f"matched={res.matched_count}, modified={res.modified_count}, "
                          f"upserts={len(res.upserted_ids or {})}")
                except BulkWriteError as bwe:
                    print("[ERR] Bulk write error:", bwe.details, file=sys.stderr)
                    sys.exit(4)
            else:
                print("[Mongo][WARN] No ops to write (все пары не вернули строку из CATALOG_ROW_SQL).")

            print(f"[Mongo] Upserts done: {len(ops)}")
        except PyMongoError as e:
            print("[ERR] Mongo upsert failed:", e, file=sys.stderr)
            sys.exit(4)
        finally:
            mc.close()

    print("[DONE] Catalog vitrine filled.")

if __name__ == "__main__":
    main()

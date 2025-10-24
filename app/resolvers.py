from typing import Any
from psycopg2 import sql
from app.utils import die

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

COMMON_UOM_MAP = {
    "мг": "миллиграмм", "г": "грамм", "мл": "миллилитр",
    "mg": "миллиграмм", "g": "грамм", "ml": "миллилитр",
}

def resolve_or_create_uom(cur, value: Any) -> int:
    if value is None:
        die("Отсутствует обязательное поле dosage_uom / dosage_uom_id")

    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        return int(value)

    uom_val = str(value).strip()

    cur.execute("select id from uom where name = %s", (uom_val,))
    r = cur.fetchone()
    if r: return int(r[0])

    cur.execute("select id from uom where symbol = %s", (uom_val,))
    r = cur.fetchone()
    if r: return int(r[0])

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
        if r: return int(r[0])
        raise

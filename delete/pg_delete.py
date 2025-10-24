# delete/pg_delete.py
from typing import Optional, Iterable
import psycopg2
from psycopg2 import sql
from .config import PG, PG_SCHEMA_DEFAULT

# точечное удаление разрешаем только из этих таблиц:
WHITELIST: set[str] = {
    "medicament",
    "pricing_current",
    "purchase", "purchase_item",
    "sale", "sale_item",
    "pharmacy", "pharmacist", "supplier", "pharmacy_address",
}

def _connect():
    return psycopg2.connect(**PG)

def delete_by_id(table: str, rec_id: int, schema: Optional[str] = None) -> bool:
    """
    Удаляет ровно одну строку из schema.table по id.
    Возвращает True, если удалено; False — если не найдено.
    НИЧЕГО не тронет за пределами указанной таблицы.
    """
    schema = schema or PG_SCHEMA_DEFAULT
    if table not in WHITELIST:
        raise ValueError(f"Deletion from table '{table}' is not allowed")

    with _connect() as conn, conn.cursor() as cur:
        q = sql.SQL("DELETE FROM {}.{} WHERE id = %s RETURNING id").format(
            sql.Identifier(schema), sql.Identifier(table)
        )
        cur.execute(q, (rec_id,))
        row = cur.fetchone()
        return row is not None

def delete_many_by_ids(table: str, ids: Iterable[int], schema: Optional[str] = None) -> tuple[int, list[int]]:
    """
    Пакетное точечное удаление (по списку id). Безопасно и быстро.
    Возвращает: (кол-во_удалённых, список_удалённых_id).
    """
    schema = schema or PG_SCHEMA_DEFAULT
    if table not in WHITELIST:
        raise ValueError(f"Deletion from table '{table}' is not allowed")

    ids = list({int(x) for x in ids})
    if not ids:
        return 0, []

    with _connect() as conn, conn.cursor() as cur:
        q = sql.SQL("DELETE FROM {}.{} WHERE id = ANY(%s) RETURNING id").format(
            sql.Identifier(schema), sql.Identifier(table)
        )
        cur.execute(q, (ids,))
        deleted = [row[0] for row in cur.fetchall()]
        return len(deleted), deleted

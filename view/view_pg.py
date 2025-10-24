#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
view_pg.py — универсальный и аккуратный табличный просмотр PostgreSQL.
Без многострочного вывода — все строки строго в одной линии.
"""

import os
import sys
import psycopg2
import psycopg2.extras
from psycopg2 import sql
from dotenv import load_dotenv, find_dotenv
from typing import Optional

# ===================== Загрузка ENV =====================
load_dotenv(find_dotenv(), override=True)

PG_DSN = dict(
    host=os.getenv("PG_HOST", "localhost"),
    port=int(os.getenv("PG_PORT", "5432")),
    user=os.getenv("PG_USER", "postgres"),
    password=os.getenv("PG_PASSWORD", "postgres"),
    dbname=os.getenv("PG_DATABASE", "postgres"),
)
PG_SCHEMAS = [s.strip() for s in os.getenv("PG_SCHEMAS", "farm_project,public").split(",") if s.strip()]


# ===================== Подключение =====================
def connect_pg():
    try:
        conn = psycopg2.connect(**PG_DSN)
        conn.autocommit = True
        with conn.cursor() as cur:
            cur.execute("set search_path to {};".format(", ".join(PG_SCHEMAS)))
        print(f"[PG] Connected to {PG_DSN['host']}:{PG_DSN['port']}/{PG_DSN['dbname']}")
        return conn
    except Exception as e:
        print(f"[ERR] Не удалось подключиться к PostgreSQL: {e}", file=sys.stderr)
        sys.exit(2)


# ===================== Универсальный просмотр =====================
def view_pg_table(table: str, record_id: Optional[int] = None, limit: int = 50):
    """Выводит таблицу PostgreSQL в аккуратном однострочном табличном формате."""
    conn = connect_pg()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            # SQL-запрос
            if record_id is not None:
                query = sql.SQL("SELECT * FROM {tbl} WHERE id = %s").format(tbl=sql.Identifier(table))
                cur.execute(query, (record_id,))
            else:
                query = sql.SQL("SELECT * FROM {tbl} ORDER BY id LIMIT %s").format(tbl=sql.Identifier(table))
                cur.execute(query, (limit,))

            rows = cur.fetchall()
            if not rows:
                print(f"[PG] Нет данных в таблице '{table}'")
                return

            # Определяем колонки и ширину
            columns = list(rows[0].keys())
            col_widths = {c: min(max(len(c), 15), 35) for c in columns}
            if "indication" in col_widths:
                col_widths["indication"] = 50  # ограничим описание

            # Заголовок
            total_width = sum(col_widths.values()) + len(columns) * 3
            print(f"[PG] Таблица {table}:")
            print("-" * total_width)
            print(" | ".join(f"{c:<{col_widths[c]}}" for c in columns))
            print("-" * total_width)

            # Строки
            for row in rows:
                values = []
                for c in columns:
                    val = str(row.get(c) or "")
                    if len(val) > col_widths[c]:
                        val = val[: col_widths[c] - 3] + "..."
                    values.append(f"{val:<{col_widths[c]}}")
                print(" | ".join(values))
            print("-" * total_width)
            print(f"[PG] Найдено записей: {len(rows)}")

    except Exception as e:
        print(f"[ERR] Ошибка при чтении таблицы '{table}': {e}", file=sys.stderr)
    finally:
        conn.close()


# Совместимость
view_table = view_pg_table
__all__ = ["connect_pg", "view_pg_table", "view_table"]

# ===================== CLI =====================
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Просмотр таблиц PostgreSQL (строго табличный формат)")
    parser.add_argument("table", help="Название таблицы (например: medicament, sale, purchase)")
    parser.add_argument("id", nargs="?", type=int, help="ID записи (опционально)")
    parser.add_argument("--limit", type=int, default=50, help="Ограничение по строкам")
    args = parser.parse_args()

    view_pg_table(args.table, args.id, args.limit)

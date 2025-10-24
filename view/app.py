#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
view/app.py — отдельное CLI для просмотра данных:
  - Mongo (витрина / поиск по каталогу)
  - PostgreSQL (таблицы системы)

Примеры:
  python view/app.py mongo "ибупрофен"
  python view/app.py pg medicament
  python view/app.py pg medicament --id 5
"""

import argparse
import sys
from view_mongo import view_catalog
from view_pg import view_pg_table


def main():
    parser = argparse.ArgumentParser(
        description="Просмотр данных (Mongo и PostgreSQL)"
    )
    sub = parser.add_subparsers(dest="target", required=True)

    # ---- Mongo ----
    p_mongo = sub.add_parser("mongo", help="Просмотр витрины MongoDB")
    p_mongo.add_argument(
        "search",
        nargs="?",
        help="Текст для поиска (опционально, если не задан — показать все)",
    )

    # ---- PostgreSQL ----
    p_pg = sub.add_parser("pg", help="Просмотр таблиц PostgreSQL")
    p_pg.add_argument("table", help="Имя таблицы (например medicament, purchase, sale)")
    p_pg.add_argument("--id", type=int, help="Показать запись по ID")
    p_pg.add_argument("--limit", type=int, help="Лимит строк (по умолчанию 50)")

    args = parser.parse_args()

    if args.target == "mongo":
        view_catalog(args.search)
    elif args.target == "pg":
        view_pg_table(args.table, args.id, args.limit)
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()

# delete/main.py
#!/usr/bin/env python3
import argparse
import sys
from delete.pg_delete import delete_by_id, delete_many_by_ids
from delete.mongo_delete import delete_card

def build_cli() -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="delete-cli",
        description="Точечное удаление по id (Postgres/Mongo). Полностью изолировано от операций создания."
    )
    sp = ap.add_subparsers(dest="target", required=True)

    # --- pg ---
    p_pg = sp.add_parser("pg", help="Удаление в Postgres по id")
    ppg_sp = p_pg.add_subparsers(dest="mode", required=True)

    p_pg_one = ppg_sp.add_parser("one", help="Удалить одну строку по id")
    p_pg_one.add_argument("--table", required=True, help="Имя таблицы (whitelist)")
    p_pg_one.add_argument("--id", type=int, required=True, help="ID записи")
    p_pg_one.add_argument("--schema", default=None, help="Схема (по умолчанию farm_project)")

    p_pg_many = ppg_sp.add_parser("many", help="Удалить несколько строк по id (через запятую)")
    p_pg_many.add_argument("--table", required=True, help="Имя таблицы (whitelist)")
    p_pg_many.add_argument("--ids", required=True, help="Список ID через запятую, напр. 1,2,3")
    p_pg_many.add_argument("--schema", default=None, help="Схема")

    # --- mongo ---
    p_m = sp.add_parser("mongo", help="Удаление карточки витрины в Mongo")
    p_m.add_argument("--pharmacy", type=int, required=True, help="pharmacy_id")
    p_m.add_argument("--medicament", type=int, required=True, help="medicament_id")
    p_m.add_argument("--use-id", action="store_true",
                     help="Если указан флаг, фильтруем по _id = 'ph:{ph}:med:{med}'. По умолчанию по полям.")

    return ap.parse_args()

def main():
    args = build_cli()

    if args.target == "pg":
        if args.mode == "one":
            ok = delete_by_id(args.table, args.id, schema=args.schema)
            if ok:
                print(f"[PG] deleted {args.schema or 'farm_project'}.{args.table} id={args.id}")
                sys.exit(0)
            else:
                print(f"[PG] not found {args.schema or 'farm_project'}.{args.table} id={args.id}")
                sys.exit(2)

        if args.mode == "many":
            ids = [int(x) for x in args.ids.split(",") if x.strip()]
            cnt, deleted = delete_many_by_ids(args.table, ids, schema=args.schema)
            print(f"[PG] deleted {cnt} rows from {args.schema or 'farm_project'}.{args.table}: {deleted}")
            sys.exit(0 if cnt else 2)

    if args.target == "mongo":
        ok = delete_card(args.pharmacy, args.medicament, use_compound_fields=not args.use_id)
        if ok:
            print(f"[Mongo] deleted card pharmacyId={args.pharmacy}, medicamentId={args.medicament}")
            sys.exit(0)
        else:
            print(f"[Mongo] not found card pharmacyId={args.pharmacy}, medicamentId={args.medicament}")
            sys.exit(2)

if __name__ == "__main__":
    main()

# update/main.py
#!/usr/bin/env python3
import argparse
import sys
import yaml

from update.pg_update import update_medicament_from_manifest_flat
from update.mongo_sync import update_showcase_attributes


def parse_args():
    ap = argparse.ArgumentParser(
        prog="update-cli",
        description="Изменение объекта по id на основе ПЛОСКОГО YAML-манифеста (PG -> write-through Mongo)."
    )
    sp = ap.add_subparsers(dest="entity", required=True)

    p_med = sp.add_parser("medicament", help="Обновить medicament по id")
    p_med.add_argument("--id", type=int, required=True, help="ID существующего препарата")
    p_med.add_argument("--file", required=True, help="Путь к YAML-манифесту изменений")
    p_med.add_argument("--no-showcase", action="store_true", help="Не обновлять Mongo витрину после COMMIT в PG")

    return ap.parse_args()


def load_yaml(path: str):
    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if data is None:
        raise ValueError("Файл манифеста пуст.")
    if not isinstance(data, dict):
        raise ValueError("Ожидался ПЛОСКИЙ объект YAML (mapping), а получено не-объект.")
    return data


def main():
    args = parse_args()

    if args.entity == "medicament":
        try:
            manifest = load_yaml(args.file)   # ПЛОСКИЙ YAML: table, поля, purposes: [...]
        except Exception as e:
            print(f"[ERR] Bad manifest: {e}", file=sys.stderr)
            sys.exit(2)

        try:
            med_id, purposes = update_medicament_from_manifest_flat(args.id, manifest)
        except ValueError as e:
            print(f"[ERR] {e}", file=sys.stderr)
            sys.exit(2)
        except Exception as e:
            print(f"[ERR] Update failed: {e}", file=sys.stderr)
            sys.exit(1)

        print(f"[OK] PG updated medicament id={med_id}. purposes={purposes or 'unchanged'}")

        if not args.no_showcase:
            try:
                n = update_showcase_attributes(med_id)
                print(f"[OK] Mongo showcase updated for {n} pharmacy cards")
            except Exception as e:
                # Не падаем: апдейт в PG уже зафиксирован.
                print(f"[WARN] Mongo write-through failed: {e}", file=sys.stderr)

        sys.exit(0)


if __name__ == "__main__":
    main()

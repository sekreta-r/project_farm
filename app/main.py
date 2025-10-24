#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import argparse
import json
from pathlib import Path

from app.utils import die, load_yaml, iter_yaml_files
from app.apply.medicament import apply_medicament
from app.apply.purchase import apply_purchase
from app.apply.sale import apply_sale

# CHANGE: импортируем текст подсказок
from app.helptext import HELP  # содержит многострочный HELP-эпилог

def apply_file(path: Path, out_json: bool = False):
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

def main():
    # CHANGE: добавили epilog=HELP и RawDescriptionHelpFormatter, чтобы в --help показать примеры/подсказки как есть
    parser = argparse.ArgumentParser(
        description="YAML-манифесты: medicament / purchase / sale (Create, write-through).",
        epilog=HELP,  # CHANGE
        formatter_class=argparse.RawDescriptionHelpFormatter  # CHANGE
    )
    # CHANGE: короткое имя команды теперь отображается в --help автоматически, required=True оставляем
    sub = parser.add_subparsers(dest="cmd", required=True)

    # CHANGE: расширили help/description у подпарсера apply
    p_apply = sub.add_parser(
        "apply",
        help="Применить один YAML-манифест.",
        description="Применить один YAML-манифест (medicament | purchase | sale)."
    )
    p_apply.add_argument("file", type=str, help="Путь к .yaml/.yml")
    p_apply.add_argument("--json", action="store_true", help="Печатать JSON-результат")

    # CHANGE: расширили help/description у подпарсера apply-dir
    p_dir = sub.add_parser(
        "apply-dir",
        help="Применить все YAML в папке рекурсивно.",
        description="Рекурсивно применить все .yaml/.yml из указанной папки и подпапок."
    )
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
                print(f"[ERR] Неожиданная ошибка на {p}: {e}")
                results.append({"file": str(p), "ok": False, "err": str(e)})
                if not args.continue_on_error:
                    break
        if args.json:
            print(json.dumps(results, ensure_ascii=False))

if __name__ == "__main__":
    main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
view_mongo.py — просмотр витрины MongoDB (каталога).
Работает с локальной MongoDB через text-поиск или regex.
Выводит все поля, включая полное описание (indication).
"""

import os
import sys
from pymongo import MongoClient
from dotenv import load_dotenv, find_dotenv
import textwrap


load_dotenv(find_dotenv(), override=True)

MONGO_DB = os.getenv("MONGO_DB", "farm_vitrine")
MONGO_COLL = os.getenv("MONGO_COLLECTION", "catalogItems")

# ======================
# Подключение
# ======================

def build_mongo_uri() -> str:
    """Собирает строку подключения из .env."""
    uri = os.getenv("MONGO_URI")
    if uri:
        return uri
    user = os.getenv("MONGO_USER")
    pw = os.getenv("MONGO_PASS")
    host = os.getenv("MONGO_HOST", "127.0.0.1")
    port = os.getenv("MONGO_PORT", "27017")
    auth_db = os.getenv("MONGO_AUTH_DB", "admin")
    if user and pw:
        return f"mongodb://{user}:{pw}@{host}:{port}/?authSource={auth_db}"
    return f"mongodb://{host}:{port}"

def connect_mongo():
    uri = build_mongo_uri()
    try:
        mc = MongoClient(uri, serverSelectionTimeoutMS=5000)
        mc.admin.command("ping")
        print(f"[Mongo] Connected: {uri}")
        col = mc[MONGO_DB][MONGO_COLL]
        return mc, col
    except Exception as e:
        print(f"[ERR] Не удалось подключиться к MongoDB ({uri}): {e}", file=sys.stderr)
        sys.exit(2)

# ======================
# Печать документа
# ======================

def print_doc(doc):
    """Печатает документ с выравниванием и переносом описания под строкой."""
    name = str(doc.get("name", ""))
    active = str(doc.get("activeSubstance", ""))
    price = f"{doc.get('price', '')}"
    qty = str(doc.get("stockQty", 0))
    pharm = str(doc.get("pharmacyName", ""))
    indication = str(doc.get("indication", "")).replace("\n", " ").strip()

    # первая строка — основные колонки
    base_row = f"{name:<35} | {active:<15} | {price:>8} | {qty:>5} | {pharm:<25} |"
    print(base_row)

    # ширина таблицы до колонки indication — подбираем из base_row
    indent_width = len(base_row.split("|")[-1]) + 1
    indent = " " * (len("name                                | activeSubstance |    price |   qty | pharmacyName              | "))

    # переносим текст индикации
    if indication:
        wrapped = textwrap.wrap(indication, width=110)  # ширина текста в описании
        for line in wrapped:
            print(f"{indent}{line}")
    else:
        print(f"{indent}-")

# ======================
# Просмотр каталога
# ======================

def view_catalog(search_text=None):
    """Просмотр каталога (поиск по тексту или вывод всех)."""
    mc, col = connect_mongo()
    try:
        if search_text:
            print(f"[Mongo] Поиск: '{search_text}'")
            # сначала пробуем text-поиск
            try:
                cursor = col.find({"$text": {"$search": search_text}}).sort("price", 1).limit(100)
            except Exception:
                # если текстового индекса нет — fallback на regex
                print("[Mongo] text-поиск недоступен, fallback через $regex")
                regex = {"$regex": search_text, "$options": "i"}
                query = {
                    "$or": [
                        {"name": regex},
                        {"activeSubstance": regex},
                        {"purposes": regex},
                        {"indication": regex},
                    ]
                }
                cursor = col.find(query).sort("price", 1).limit(100)
        else:
            cursor = col.find({}).sort("price", 1).limit(100)

        # Заголовок таблицы
        header = (
            f"{'name':35} | {'activeSubstance':15} | {'price':>8} | {'qty':>5} | {'pharmacyName':25} | indication"
        )
        print(header)
        print("-" * len(header))

        count = 0
        for doc in cursor:
            print_doc(doc)
            count += 1

        print(f"\n[Mongo] Найдено документов: {count}")
    except Exception as e:
        print(f"[ERR] Mongo view failed: {e}", file=sys.stderr)
    finally:
        mc.close()

# ======================
# CLI интерфейс
# ======================

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Просмотр витрины MongoDB (каталог товаров)")
    parser.add_argument("search", nargs="?", help="Текст для поиска (опционально)")
    args = parser.parse_args()
    view_catalog(args.search)

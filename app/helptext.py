# app/helptext.py

HELP = r"""
Примеры команд
--------------

Запуск одного манифеста:
  python -m app.main apply manifests/medicament/001-ibuprofen.yaml

Прогнать все манифесты в папке (рекурсивно):
  python -m app.main apply-dir manifests/

То же, но печатать JSON-результаты:
  python -m app.main apply-dir manifests/ --json 

Типовые кейсы
-------------

• Создать препарат (med-create), но карточки в Mongo появятся
  только при наличии цены и положительного остатка:
  - сначала:   apply manifests/medicament/*.yaml
  - затем:     apply manifests/purchase/*.yaml  (авто-наценка 15%)
  - опционально: apply manifests/sale/*.yaml

Флаги
-----
  --json               Печатать результаты в JSON.
  -h, --help           Показать эту справку.
"""

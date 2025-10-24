# update/pg_update.py (фрагмент)
from typing import Optional, Iterable, Dict, Any, Tuple, List
import psycopg2
from psycopg2 import sql
from .config import PG, PG_SCHEMA

def _connect():
    return psycopg2.connect(**PG)

def _ensure_id_by_name(cur, table: str, name: str) -> int:
    cur.execute(sql.SQL("SELECT id FROM {}.{} WHERE name = %s").format(
        sql.Identifier(PG_SCHEMA), sql.Identifier(table)
    ), (name,))
    row = cur.fetchone()
    if row:
        return row[0]
    cur.execute(sql.SQL("INSERT INTO {}.{}(name) VALUES(%s) RETURNING id").format(
        sql.Identifier(PG_SCHEMA), sql.Identifier(table)
    ), (name,))
    return cur.fetchone()[0]

def _get_medicament(cur, med_id: int) -> bool:
    cur.execute(sql.SQL("SELECT 1 FROM {}.{} WHERE id = %s").format(
        sql.Identifier(PG_SCHEMA), sql.Identifier("medicament")
    ), (med_id,))
    return bool(cur.fetchone())

def update_medicament_from_manifest_flat(med_id: int, flat: Dict[str, Any]) -> Tuple[int, List[str]]:
    """
    ПЛОСКИЙ манифест вида:
      table: medicament
      name: ...
      dosage_form: ...
      active_substance: ...
      dosage_amount: 100
      dosage_uom: "мг"
      min_age: 12
      state_reg_date: "2020-01-15"
      state_reg_number: "..."
      indication: "..."
      purposes: [ "a", "b" ]

    Возвращает: (medicament_id, final_purposes_names)
    """
    if not isinstance(flat, dict):
        raise ValueError("Манифест должен быть объектом (mapping), а не списком.")

    table = flat.get("table")
    if table and table != "medicament":
        raise ValueError(f"Этот апдейтер поддерживает только table: medicament, получено: {table!r}")

    with _connect() as conn, conn.cursor() as cur:
        # 1) проверка существования
        if not _get_medicament(cur, med_id):
            raise ValueError(f"medicament id={med_id} не существует")

        # 2) готовим UPDATE по переданным полям
        upd_fields = []
        upd_values = []

        # ссылки-справочники
        if "dosage_form" in flat and flat["dosage_form"] is not None:
            df_id = _ensure_id_by_name(cur, "dosage_form", str(flat["dosage_form"]))
            upd_fields.append(sql.SQL("dosage_form_id = %s")); upd_values.append(df_id)

        if "active_substance" in flat and flat["active_substance"] is not None:
            as_id = _ensure_id_by_name(cur, "active_substance", str(flat["active_substance"]))
            upd_fields.append(sql.SQL("active_substance_id = %s")); upd_values.append(as_id)

        if "dosage_uom" in flat and flat["dosage_uom"] is not None:
            u_id = _ensure_id_by_name(cur, "uom", str(flat["dosage_uom"]))
            upd_fields.append(sql.SQL("dosage_uom_id = %s")); upd_values.append(u_id)

        # простые поля (только те, что реально пришли)
        mapping = {
            "name": "name",
            "dosage_amount": "dosage_amount",
            "min_age": "min_age_years",
            "state_reg_date": "state_reg_date",
            "state_reg_number": "state_reg_number",
            "indication": "indication",
        }
        for key, col in mapping.items():
            if key in flat:
                upd_fields.append(sql.SQL(f"{col} = %s"))
                upd_values.append(flat[key])

        if upd_fields:
            q = sql.SQL("UPDATE {}.{} SET {} WHERE id = %s").format(
                sql.Identifier(PG_SCHEMA),
                sql.Identifier("medicament"),
                sql.SQL(", ").join(upd_fields)
            )
            cur.execute(q, (*upd_values, med_id))

        # 3) purposes: заменяем полностью, если список передан
        final_purposes_names: List[str] = []
        if "purposes" in flat and flat["purposes"] is not None:
            values = flat["purposes"]
            if isinstance(values, (str, int)):
                values = [values]
            if not isinstance(values, list):
                raise ValueError("Поле 'purposes' должно быть списком строк.")
            # удалить старые
            cur.execute(sql.SQL("DELETE FROM {}.{} WHERE medicament_id = %s").format(
                sql.Identifier(PG_SCHEMA), sql.Identifier("medicament_purpose")
            ), (med_id,))
            # вставить новые
            rows = []
            for name in values:
                pid = _ensure_id_by_name(cur, "purpose", str(name))
                rows.append((med_id, pid))
                final_purposes_names.append(str(name))
            if rows:
                cur.executemany(sql.SQL("INSERT INTO {}.{}(medicament_id, purpose_id) VALUES(%s,%s)").format(
                    sql.Identifier(PG_SCHEMA), sql.Identifier("medicament_purpose")
                ).as_string(cur), rows)

        # коммит выполнит контекст-менеджер
        return med_id, final_purposes_names

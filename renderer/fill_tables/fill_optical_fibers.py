from typing import Dict, Any
from docx import Document

from renderer.table_utils import find_table_by_headers, clear_table_body, set_cell


# ============================================================
# 1. Определение "оптики" — максимально гибкое
# ============================================================

OPTICAL_KEYWORDS = [
    "оптик", "оптичес", "оптовол", "волокон",
    "дот", "дотс", "оцк", "окн", "оксн", "ок-с",
    "fiber", "ftth", "sm", "g.65", "g.652", "g.657",
]


def is_optical(row: dict) -> bool:
    """
    Определение, является ли кабель оптическим.
    Работает для всех вариантов:
    - "Оптический"
    - "ДОТс-П-08У(1х8)"
    - "ОКСН"
    - "волоконно-оптическая линия"
    """

    ct = (row.get("cable_type") or "").lower()
    rat = (row.get("rationale") or "").lower()

    for kw in OPTICAL_KEYWORDS:
        if kw in ct or kw in rat:
            return True

    return False


# ============================================================
# 2. Основной модуль заполнения таблицы оптики
# ============================================================

def fill_optical_fibers(doc: Document, data: Dict[str, Any]) -> None:
    """
    Заполняет таблицу оптических волокон (Вариант A):
    - берём данные из tables.cable_sections
    - вставляем только длину, результат
    - остальное ставим "-"
    """

    print("\n=== [OPTICAL] Заполнение таблицы оптических волокон ===")

    rows = (data.get("tables", {}) or {}).get("cable_sections") or []

    # отладка содержимого
    print(f"[DBG] Всего строк в cable_sections: {len(rows)}")
    # for r in rows:
    #     print("[DBG] SECTION:", r)

    # фильтруем только оптические кабели
    optical_rows = []
    for r in rows:
        if is_optical(r):
            #print(f"[DBG] -> ОПТИКА: id={r.get('id')} | cable_type={r.get('cable_type')} | rationale={r.get('rationale')}")
            optical_rows.append(r)

    print(f"[DBG] Оптических строк найдено: {len(optical_rows)}")

    # ищем таблицу по ключевым словам
    tbl = find_table_by_headers(
        doc,
        ["№", "ов", "длина", "затух", "затух", "результ", "км"],
        min_match=6,
    )

    if not tbl:
        print("[WARN] Таблица оптики НЕ найдена.")
        return

    print(f"[OK] Таблица оптики найдена: столбцов = {len(tbl.rows[0].cells)}")

    # очищаем строки таблицы
    clear_table_body(tbl)
    print("[DBG] Старые строки таблицы очищены.")

    inserted = 0

    for i, r in enumerate(optical_rows, start=1):
        cells = tbl.add_row().cells

        # Доступные поля:
        # id, length_m, cable_type, rationale, pairs_or_cores

        length_m = r.get("length_m")
        result = r.get("result", "-") if "result" in r else "-"
        trace_id = r.get("trace_id", "")
        #print(f"[DBG] Вставка строки #{i}: length_m={length_m}, result={result}")

        # 0 — № ОВ
        set_cell(cells[0], f"{i}.  {trace_id}" if trace_id else f"{i}.")

        # 1 — Цвет модуля (нет в JSON)
        set_cell(cells[1], "-")

        # 2 — Цвет ОВ (нет в JSON)
        set_cell(cells[2], "-")

        # 3 — Затухание А–Б
        set_cell(cells[3], "-")

        # 4 — Затухание Б–А
        set_cell(cells[4], "-")

        # 5 — Результат тестирования
        set_cell(cells[5], result)

        # 6 — Оптическая длина ОВ, км
        if length_m:
            try:
                km = float(length_m) / 1000
                set_cell(cells[6], f"{km:.3f}")
            except:
                set_cell(cells[6], "-")
        else:
            set_cell(cells[6], "-")

        inserted += 1

    print(f"[OK] Вставлено строк: {inserted}")
    print("=== [OPTICAL] Готово ===")

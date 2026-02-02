# renderer/fill_tables/fill_cable_tracks.py
from typing import Dict, Any
from docx import Document

from renderer.table_utils import find_table_by_headers, clear_table_body, set_cell


def fill_cable_tracks(doc: Document, data: Dict[str, Any]) -> None:
    """
    Таблица:
    Трасса | Начальная точка | Конечная | Длина, м | Кабель | Примечание
    Заполняется из tables.cable_journal массива.
    """
    rows = (data.get("tables", {}) or {}).get("cable_journal") or []

    # Поиск таблицы по ключевым словам
    tbl = find_table_by_headers(
        doc,
        [
            "Трасса",
            "Начальная точка",
            "Конечная точка",
            "Длина, м",
            "Кабель",
            "Примечание"
        ],
        min_match=5
    )

    if not tbl:
        print("[WARN] Таблица кабельных трасс не найдена.")
        return

    # Чистим старые строки (кроме заголовка)
    clear_table_body(tbl)

    # Заполняем
    for r in rows:
        row_cells = tbl.add_row().cells

        set_cell(row_cells[0], r.get("trace_id", ""))
        set_cell(row_cells[1], r.get("start_point", ""))
        set_cell(row_cells[2], r.get("end_point", ""))
        set_cell(row_cells[3], r.get("length_m", ""))
        set_cell(row_cells[4], r.get("cable_mark", ""))
        set_cell(row_cells[5], r.get("notes", ""))


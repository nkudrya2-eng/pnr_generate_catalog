# renderer/fill_tables/fill_cable_journal.py
from typing import Dict, Any
from docx import Document

from renderer.table_utils import find_table_by_headers, clear_table_body, set_cell


def fill_cable_journal(doc: Document, data: Dict[str, Any]) -> None:
    """
    Заполняет таблицу кабельного журнала (итоги тестирования линий).
    Колонки:
    № линии (по кабельному журналу)
    Длина
    Обобщенный результат тестирования
    Примечание
    """

    rows = (data.get("tables", {}) or {}).get("cable_journal") or []

    tbl = find_table_by_headers(
        doc,
        [
            "идентификатор линии",
            "Длина",
            "Обобщенный результат",
            "Примечание"
        ],
        min_match=2,
    )

    if not tbl:
        print("[WARN] Таблица кабельного журнала не найдена.")
        return

    # Удаляем ВСЕ строки кроме первой
    clear_table_body(tbl)

    for i, r in enumerate(rows, start=1):
        row = tbl.add_row().cells

        # № линии (порядковый номер)
        set_cell(row[0], i)

        # идентификатор линии (trace_id)
        set_cell(row[1], r.get("trace_id", ""))

        # длина
        length = r.get("length_m", "")
        set_cell(row[2], str(length))

        # обобщенный результат
        result = r.get("result", "")
        set_cell(row[3], result)

        # примечание
        notes = r.get("notes", "")
        set_cell(row[4], notes)

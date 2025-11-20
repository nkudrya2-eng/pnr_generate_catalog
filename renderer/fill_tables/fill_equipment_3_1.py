# renderer_pnr/fill_tables/fill_equipment_3_1.py
from typing import Dict, Any
from docx import Document

from renderer.table_utils import find_table_by_headers, _set_cell_text_no_first_line_indent


def fill_equipment_3_1(doc: Document, data: Dict[str, Any]) -> None:
    rows = (data.get("tables", {}) or {}).get("equipment_3_1") or []

    tbl = find_table_by_headers(
        doc,
        ['№', 'Наименование', 'Тип/Модель', 'Виды работ'],  # подправь под свой шаблон!
        min_match=2
    )

    if not tbl:
        print("[WARN] Таблица 3.1 не найдена.")
        return

    for row in list(tbl.rows)[1:]:
        tbl._element.remove(row._element)

    for r in rows:
        cells = tbl.add_row().cells
        _set_cell_text_no_first_line_indent(cells[0], str(r.get("n", "")))
        _set_cell_text_no_first_line_indent(cells[1], r.get("title", ""))
        _set_cell_text_no_first_line_indent(cells[2], r.get("type_or_model", ""))
        _set_cell_text_no_first_line_indent(cells[3], r.get("work", ""))

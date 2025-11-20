# renderer_pnr/fill_tables/fill_calc_4_1.py
from typing import Dict, Any
from docx import Document

from renderer.table_utils import find_table_by_headers, _set_cell_text_no_first_line_indent


def fill_calc_4_1(doc: Document, data: Dict[str, Any]) -> None:
    rows = (data.get("tables", {}) or {}).get("calc_4_1") or []

    tbl = find_table_by_headers(
        doc,
        ['№ п/п', 'Наименование оборудования', 'Кол-во, шт.', 'Обоснование расчета', 'Ки', 'Ку'],  # подправь под шаблон
        min_match=3
    )

    if not tbl:
        print("[WARN] Таблица 4.1 не найдена.")
        return

    for row in list(tbl.rows)[1:]:
        tbl._element.remove(row._element)

    for r in rows:
        cells = tbl.add_row().cells

        _set_cell_text_no_first_line_indent(cells[0], str(r.get("n", "")))
        _set_cell_text_no_first_line_indent(cells[1], r.get("item", ""))
        _set_cell_text_no_first_line_indent(cells[2], str(r.get("qty", "")))
        _set_cell_text_no_first_line_indent(cells[3], r.get("rationale", ""))
        _set_cell_text_no_first_line_indent(cells[4], str(r.get("ki", "")))
        _set_cell_text_no_first_line_indent(cells[5], str(r.get("ku", "")))

# renderer_pnr/fill_tables/fill_ferp_4_2.py
from typing import Dict, Any
from docx import Document

from renderer.table_utils import find_table_by_headers, _set_cell_text_no_first_line_indent


def fill_table_ferp_4_2(doc: Document, data: Dict[str, Any]) -> None:
    rows = (data.get("tables", {}) or {}).get("ferp_4_2") or []

    tbl = find_table_by_headers(
        doc,
        ['Код расценки', 'Наименование вида работ', 'Ед. изм.', 'Кол-во', 'Обоснование'],
        min_match=4
    )

    if not tbl:
        print("[WARN] Таблица 4.2 (ФЕРп) не найдена в шаблоне.")
        return

    # Удаление старых строк кроме заголовка
    for row in list(tbl.rows)[1:]:
        tbl._element.remove(row._element)

    # Добавление строк
    for r in rows:
        cells = tbl.add_row().cells
        _set_cell_text_no_first_line_indent(cells[0], r.get("code", ""))
        _set_cell_text_no_first_line_indent(cells[1], r.get("title", ""))
        _set_cell_text_no_first_line_indent(cells[2], r.get("unit", ""))

        qty = r.get("qty", "")
        qty_str = f"{qty}".replace(".", ",") if isinstance(qty, float) else str(qty) if qty is not None else ""
        _set_cell_text_no_first_line_indent(cells[3], qty_str)

        _set_cell_text_no_first_line_indent(cells[4], r.get("rationale", ""))

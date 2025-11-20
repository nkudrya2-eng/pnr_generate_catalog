# renderer/table_utils.py
from typing import List
from docx import Document


def find_table_by_headers(doc: Document, headers: List[str], min_match: int = 2):
    for tbl in doc.tables:
        if not tbl.rows:
            continue

        row0 = tbl.rows[0]
        texts = [c.text.strip().lower() for c in row0.cells]
        score = sum(1 for h in headers if h.lower() in texts)

        if score >= min_match:
            return tbl

    return None


def clear_table_body(tbl):
    for row in list(tbl.rows)[1:]:
        tbl._element.remove(row._element)


def set_cell(cell, text: str):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.first_line_indent = 0
    p.add_run(str(text))


def _set_cell_text_no_first_line_indent(cell, text: str):
    cell.text = ""
    p = cell.paragraphs[0]
    p.paragraph_format.first_line_indent = 0
    p.add_run(str(text))
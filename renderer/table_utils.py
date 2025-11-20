# renderer/table_utils.py
from typing import List, Any
from docx import Document


def find_table_by_headers(doc: Document, headers: List[str], min_match: int = 2):
    """
    Улучшенный поиск таблиц:
    - анализирует первые 3 строки
    - ищет ключевые слова в любой ячейке
    - работает с переносами строк и объединёнными ячейками
    - позволяет находить таблицы с многострочными заголовками (как оптика)
    """

    for tbl in doc.tables:
        if not tbl.rows:
            continue

        # собираем текст первых 3 строк таблицы
        collected = []
        for r in tbl.rows[:3]:
            for c in r.cells:
                txt = c.text.replace("\n", " ").strip().lower()
                if txt:
                    collected.append(txt)

        # создаём единый текстовый массив для поиска
        joined = " | ".join(collected)

        # считаем совпадения ключевых слов
        score = sum(1 for h in headers if h.lower() in joined)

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
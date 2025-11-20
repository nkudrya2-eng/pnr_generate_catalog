from typing import Dict, Any
from docx import Document
from loguru import logger

from renderer.table_utils import find_table_by_headers, clear_table_body, set_cell
from renderer.utils_optical import is_optical


def fill_cable_journal_basic(doc: Document, data: Dict[str, Any]) -> None:
    """
    Заполняет таблицу НЕ оптических линий.
    Колонки в шаблоне:
        0: № линии по кабельному журналу, идентификатор
        1: Длина
        2: Обобщенный результат тестирования
        3: Примечание
    """

    logger.info("=== [CABLE JOURNAL] Заполнение таблицы НЕ-оптики ===")

    rows = (data.get("tables", {}) or {}).get("cable_journal") or []

    logger.debug(f"Всего строк в cable_journal: {len(rows)}")
    for r in rows:
        logger.debug(f"[ROW] {r}")

    # фильтрация — исключаем оптику
    non_optical = []
    for r in rows:
        if not is_optical(r):
            logger.debug(f"[NON-OPTICAL] trace_id={r.get('trace_id')} | type={r.get('cable_type')}")
            non_optical.append(r)
        else:
            logger.debug(f"[SKIP OPTICAL] trace_id={r.get('trace_id')}")

    logger.info(f"Найдено НЕ оптических строк: {len(non_optical)}")

    # ищем таблицу
    tbl = find_table_by_headers(
        doc,
        ["№", "идентификатор", "длина", "результ", "примеч"],
        min_match=5,
    )

    if not tbl:
        logger.warning("Таблица не-оптики НЕ найдена в шаблоне!")
        return

    logger.success(f"Таблица не-оптики найдена. Столбцов = {len(tbl.rows[0].cells)}")

    # очищаем старые строки
    clear_table_body(tbl)
    logger.debug("Очистка тела таблицы выполнена.")

    inserted = 0

    for i, r in enumerate(non_optical, start=1):
        cells = tbl.add_row().cells

        trace_id = r.get("trace_id", "")
        length = r.get("length_m", "")
        result = r.get("result", "")
        notes = r.get("notes", "")

        # logger.debug(
        #     f"[INSERT #{i}] trace_id={trace_id}, length={length}, result={result}, notes={notes}"
        # )

        # 1. № + идентификатор
        set_cell(cells[0], i)
        set_cell(cells[1], str(trace_id))
        # 2. Длина
        set_cell(cells[2], str(length))

        # 3. Результат
        set_cell(cells[3], result or "-")

        # 4. Примечание
        set_cell(cells[4], notes or "-")

        inserted += 1

    logger.success(f"Вставлено строк не-оптики: {inserted}")
    logger.info("=== [CABLE JOURNAL] Готово ===")

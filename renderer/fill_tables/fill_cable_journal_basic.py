from typing import Dict, Any, List
from docx import Document
from loguru import logger

from renderer.table_utils import find_table_by_headers, clear_table_body, set_cell
from renderer.utils_optical import is_optical


def extract_non_optical_entries(journal_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Возвращает только НЕ-оптические строки кабельного журнала.
    """
    non_optical = []
    for entry in journal_rows:
        if not is_optical(entry):
            non_optical.append(entry)
    return non_optical


def append_non_optical_row(table, index: int, entry: Dict[str, Any]) -> None:
    """
    Добавляет в таблицу одну строку НЕ-оптической линии.
    Структура столбцов:
        0: №
        1: Идентификатор
        2: Длина
        3: Результат
        4: Примечание
    """
    cells = table.add_row().cells

    trace_id = entry.get("trace_id", "")
    length_m = entry.get("length_m", "")
    result = entry.get("result", "")
    notes = entry.get("notes", "")

    set_cell(cells[0], index)
    set_cell(cells[1], str(trace_id))
    set_cell(cells[2], str(length_m))
    set_cell(cells[3], result or "-")
    set_cell(cells[4], notes or "-")


def fill_cable_journal_basic(doc: Document, data: Dict[str, Any]) -> None:
    """
    Заполняет таблицу НЕ оптических линий кабельного журнала.
    Ожидаемые колонки:
        0: № линии
        1: Идентификатор
        2: Длина, м
        3: Обобщенный результат тестирования
        4: Примечание
    """
    logger.info("=== [CABLE JOURNAL] Заполнение таблицы НЕ-оптики ===")

    # 1. Получаем исходные строки
    journal_rows = (data.get("tables", {}) or {}).get("cable_journal") or []
    logger.debug(f"Всего строк в cable_journal: {len(journal_rows)}")

    # 2. Фильтруем НЕ-оптические линии
    non_optical_entries = extract_non_optical_entries(journal_rows)
    logger.info(f"Найдено НЕ оптических строк: {len(non_optical_entries)}")

    if not non_optical_entries:
        logger.warning("Нет данных для заполнения НЕ-оптической таблицы.")
        return

    # 3. Ищем таблицу в документе
    table = find_table_by_headers(
        doc,
        ["№", "идентификатор", "длина", "результ", "примеч"],
        min_match=5,
    )

    if not table:
        logger.warning("Таблица не-оптики НЕ найдена в шаблоне!")
        return

    logger.success(f"Таблица не-оптики найдена. Столбцов: {len(table.rows[0].cells)}")

    # 4. Очищаем содержимое таблицы (кроме заголовка)
    clear_table_body(table)
    logger.debug("Тело таблицы очищено.")

    # 5. Заполняем строки
    for index, entry in enumerate(non_optical_entries, start=1):
        append_non_optical_row(table, index, entry)

    logger.success(f"Вставлено строк не-оптики: {len(non_optical_entries)}")
    logger.info("=== [CABLE JOURNAL] Готово ===")

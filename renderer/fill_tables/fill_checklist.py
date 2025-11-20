# renderer/fill_tables/fill_checklist.py
from typing import Dict, Any
from docx import Document

from renderer.table_utils import find_table_by_headers, clear_table_body, set_cell


def fill_checklist(doc: Document, data: Dict[str, Any]) -> None:
    """
    Заполняет таблицу Приложения (чек-лист испытаний)
    Заполняем:
    - № (порядковый номер)
    - Канал (ID) = trace_id

    Остальные столбцы оставляем пустыми.
    """

    # используем таблицу cable_journal как источник каналов
    rows = (data.get("tables", {}) or {}).get("cable_journal") or []

    tbl = find_table_by_headers(
        doc,
        [
            "№",
            "Канал (ID)",
            "СКС целостность (Pass/Fail)",
            "Проверка Iperf",
            "Ping",
            "В выборке iPerf (☐)",      # TCP ≥ 960
            "TCP ≥90%Мбит/с",    # UDP loss
            "UDP Loss ≤0,5%",  # UDP jitter
            "Итог (OK/Fail)"
        ],
        min_match=3,
    )

    if not tbl:
        print("[WARN] Таблица чек-листа (Приложение) не найдена.")
        return

    clear_table_body(tbl)

    for i, r in enumerate(rows, start=1):
        cells = tbl.add_row().cells

        # 0 — №
        set_cell(cells[0], i)

        # 1 — Канал (ID)
        set_cell(cells[1], r.get("trace_id", ""))

        # Остальное ЛУЧШЕ оставить пустым
        # но структура таблицы неизменна
        for col in range(2, len(cells)):
            set_cell(cells[col], "")

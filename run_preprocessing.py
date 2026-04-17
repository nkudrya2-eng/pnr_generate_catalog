import json
import re
import sys
import time
from pathlib import Path
from typing import List, Dict, Any

import openpyxl
from loguru import logger

from config import Config
from llm.factory import create_llm
from extractor.json_utils import JsonFinder

# Хардкод пути по задаче
TARGET_DIR = Path(r"c:\Users\n.kudrya\Documents\Работа\Ермаковский\КСБ\2026-02-09 (отправка полного комплекта)\Спецификации")

FILTER_PROMPT_TEMPLATE = """
Ты — инженер-сметчик. Твоя задача — проанализировать список оборудования и оставить ТОЛЬКО то, что подлежит ПНР (Пусконаладочным работам).

ВХОДНЫЕ ДАННЫЕ:
Имя проекта: {project_name}
Список:
{json_data}

ИНСТРУКЦИЯ:
Верни JSON объект в формате:
{{
    "project_name": "{project_name}",
    "source_file": "{filename}",
    "filtered_equipment": [
        {{ "pos": "...", "name": "...", "model": "...", "qty": ... }}
    ]
}}

ПРАВИЛА ФИЛЬТРАЦИИ (ЧТО ОСТАВИТЬ):
1. Оставляй активное оборудование (коммутаторы, камеры, серверы, ИБП, контроллеры).
2. Оставляй сложные устройства, требующие настройки или измерений.

ПРАВИЛА ФИЛЬТРАЦИИ (ЧТО УДАЛИТЬ/ВЫБРОСИТЬ):
1. УДАЛИ Кабельную продукцию (UTP, оптика, силовые кабели).
2. УДАЛИ Трубы, лотки, короба, гофру, металлорукава.
3. УДАЛИ Крепеж (гайки, болты, анкеры, стяжки, дюбели).
4. УДАЛИ Пассивную коммутацию (патч-корды, коннекторы, розетки, пигтейлы), если они не часть активного прибора.
5. УДАЛИ Материалы (изолента, маркеры).
6. УДАЛИ Софт и лицензии (если это отдельные позиции без "железа").

Верни ТОЛЬКО валидный JSON.
"""

def sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "_", name).strip()

def extract_project_name(wb: openpyxl.Workbook) -> str:
    if "Штампы" in wb.sheetnames:
        val = wb["Штампы"]["P44"].value
        if val:
            return str(val).strip()
    return "Unknown_Project"

def extract_raw_table(wb: openpyxl.Workbook) -> List[Dict[str, Any]]:
    if "Ввод данных" not in wb.sheetnames:
        return []
    
    ws = wb["Ввод данных"]
    rows = list(ws.iter_rows(values_only=True))
    
    # Эвристика поиска заголовка
    header_idx = -1
    for i, row in enumerate(rows):
        r_str = [str(c).lower() for c in row if c]
        if any("наименование" in x for x in r_str) and any("кол" in x for x in r_str):
            header_idx = i
            break
            
    if header_idx == -1:
        logger.warning("Не найден заголовок таблицы")
        return []

    data = []
    # Предполагаем структуру: 0=Поз, 1=Наим, 2=Тип, 3=Код, 4=Поставщик, 5=Ед, 6=Кол
    for row in rows[header_idx+1:]:
        if not row or not row[1]: # Нет наименования
            continue
            
        try:
            item = {
                "pos": str(row[0]) if row[0] else "",
                "name": str(row[1]).strip(),
                "model": str(row[2]).strip() if len(row) > 2 and row[2] else "",
                "qty": row[6] if len(row) > 6 and row[6] else 0
            }
            # Пропускаем явные заголовки разделов (где нет количества)
            if not item["qty"]:
                continue
                
            data.append(item)
        except Exception:
            continue
            
    return data

def process_file(xlsx_path: Path, cfg: Config, llm):
    logger.info(f"--- Препроцессинг: {xlsx_path.name} ---")
    
    try:
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    except Exception as e:
        logger.error(f"Ошибка открытия XLSX: {e}")
        return

    project_name = extract_project_name(wb)
    raw_items = extract_raw_table(wb)
    
    if not raw_items:
        logger.warning(f"Пустая таблица в {xlsx_path.name}")
        return

    logger.info(f"Проект: {project_name}, Позиций: {len(raw_items)}")

    # Формируем промпт
    json_str = json.dumps(raw_items, ensure_ascii=False, indent=2)
    prompt = FILTER_PROMPT_TEMPLATE.format(
        project_name=project_name,
        json_data=json_str,
        filename=xlsx_path.name
    )

    # Запрос к LLM
    logger.info("Фильтрация через Gemini...")
    response = llm.generate(prompt)
    
    clean_json_str = JsonFinder.extract_first_json(response)
    if not clean_json_str:
        logger.error("LLM не вернула JSON")
        return

    # Сохранение
    safe_name = sanitize_filename(project_name)
    if safe_name == "Unknown_Project":
        safe_name = xlsx_path.stem

    out_path = xlsx_path.parent / f"{safe_name}.json"
    
    try:
        parsed = json.loads(clean_json_str)
        out_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.success(f"Сохранен очищенный JSON: {out_path.name}")
    except Exception as e:
        logger.error(f"Ошибка сохранения JSON: {e}")

def main():
    cfg = Config.load()
    cfg.use_llm = True # Обязательно для фильтрации
    llm = create_llm(cfg)
    
    files = list(TARGET_DIR.glob("*.xlsx"))
    logger.info(f"Найдено файлов: {len(files)}")
    
    for f in files:
        if f.name.startswith("~$"): continue
        process_file(f, cfg, llm)
        time.sleep(2)

if __name__ == "__main__":
    main()
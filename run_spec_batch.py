"""Legacy batch helper. Primary entrypoint is run_auto_pipeline.py."""
import sys
import json
from pathlib import Path
from typing import List, Dict, Any, Optional

import openpyxl
from loguru import logger

# Импорты из существующего проекта
from config import Config
from llm.factory import create_llm
from prompt.builder import PromptBuilder
from extractor.json_utils import JsonFinder
from main import normalize_and_write_json, countdown


def extract_project_info(wb: openpyxl.Workbook) -> str:
    """Извлекает имя проекта из листа 'Штампы', ячейка P44."""
    try:
        if "Штампы" in wb.sheetnames:
            ws = wb["Штампы"]
            val = ws["P44"].value
            if val:
                return str(val).strip()
    except Exception as e:
        logger.warning(f"Не удалось извлечь имя проекта из P44: {e}")
    return "Неизвестный проект"


def extract_equipment_table(wb: openpyxl.Workbook) -> List[Dict[str, Any]]:
    """
    Парсит лист 'Ввод данных'. Ищет заголовок и собирает данные.
    Ожидаемые колонки (примерно):
    Поз. | Наименование | Тип/Марка | Код | Поставщик | Ед.изм | Кол.
    """
    if "Ввод данных" not in wb.sheetnames:
        logger.warning("Лист 'Ввод данных' не найден")
        return []

    ws = wb["Ввод данных"]
    rows = list(ws.iter_rows(values_only=True))
    
    header_idx = -1
    # Ищем строку заголовка по ключевым словам
    for i, row in enumerate(rows):
        row_str = [str(c).lower() for c in row if c]
        if any("наименование" in c for c in row_str) and any("кол." in c for c in row_str):
            header_idx = i
            break
    
    if header_idx == -1:
        logger.warning("Не найден заголовок таблицы на листе 'Ввод данных'")
        return []

    # Определяем индексы колонок (простая эвристика по порядку, так как структура жесткая)
    # Обычно: 0=Поз, 1=Наименование, 2=Тип, 3=Код, 4=Поставщик, 5=Ед, 6=Кол
    # Но лучше чуть гибче, если вдруг сдвиг
    
    data = []
    # Проходим по строкам после заголовка
    for row in rows[header_idx + 1:]:
        if not row or all(c is None for c in row):
            continue
            
        # Пропускаем строки, где нет наименования (обычно колонка 1)
        name = row[1] if len(row) > 1 else None
        if not name:
            continue

        item = {
            "pos": row[0],
            "name": str(name).strip(),
            "model": str(row[2]).strip() if len(row) > 2 and row[2] else "",
            "code": str(row[3]).strip() if len(row) > 3 and row[3] else "",
            "vendor": str(row[4]).strip() if len(row) > 4 and row[4] else "",
            "unit": str(row[5]).strip() if len(row) > 5 and row[5] else "",
            "qty": row[6] if len(row) > 6 else 0
        }
        
        # Фильтрация совсем пустых строк или заголовков разделов (где нет кол-ва)
        # Хотя заголовки разделов (напр. "1. Оборудование") могут быть полезны для контекста,
        # но LLM лучше дать сырой список.
        data.append(item)

    return data


def process_spec_file(file_path: Path, cfg: Config, llm, prompt_builder: PromptBuilder):
    logger.info(f"--- Обработка файла: {file_path.name} ---")
    context_text = ""
    
    if file_path.suffix.lower() == ".xlsx":
        try:
            wb = openpyxl.load_workbook(file_path, data_only=True)
            project_name = extract_project_info(wb)
            raw_items = extract_equipment_table(wb)
            
            if not raw_items:
                logger.warning("Не найдено оборудование для обработки.")
                return

            # Формируем текстовое представление для LLM
            context_text = f"ИМЯ ПРОЕКТА (из штампа): {project_name}\n\n"
            context_text += "ТАБЛИЦА ОБОРУДОВАНИЯ (Raw Data):\n"
            context_text += json.dumps(raw_items, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Ошибка обработки XLSX {file_path}: {e}")
            return
            
    elif file_path.suffix.lower() == ".json":
        try:
            json_data = json.loads(file_path.read_text(encoding="utf-8"))
            context_text = f"ИСТОЧНИК ДАННЫХ: {file_path.name}\n\n"
            context_text += "JSON ДАННЫЕ:\n"
            context_text += json.dumps(json_data, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Ошибка чтения JSON {file_path}: {e}")
            return
    else:
        return

    # Создаем папку вывода
    out_dir = cfg.output_dir / file_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)

    # Сохраняем артефакты
    (out_dir / "extracted_context.txt").write_text(context_text, encoding="utf-8")

    # Генерируем промпт
    prompt = prompt_builder.build(context_text, file_path.name)
    (out_dir / "used_prompt.txt").write_text(prompt, encoding="utf-8")

    logger.info("Отправка запроса в LLM...")
    raw_response = llm.generate(prompt)
    
    # Сохраняем сырой ответ
    (out_dir / "raw_response.txt").write_text(raw_response, encoding="utf-8")

    # Парсим JSON
    extracted_json = JsonFinder.extract_first_json(raw_response)
    if extracted_json:
        validated_path = out_dir / "validated.json"
        ok = normalize_and_write_json(validated_path, extracted_json, debug_dump_path=out_dir / "validated_invalid.txt")
        if ok:
            logger.success(f"JSON успешно создан: {validated_path}")
        else:
            logger.error("JSON не прошел валидацию/нормализацию.")
    else:
        logger.error("Не удалось найти JSON в ответе LLM.")


def main():
    cfg = Config.load()
    # Принудительно включаем LLM, так как задача на генерацию
    cfg.use_llm = True 
    
    llm = create_llm(cfg)
    prompt_builder = PromptBuilder(cfg.prompt_file, cfg.schema_json, cfg.service)

    files = list(cfg.spec_batch_target_dir.glob("*.xlsx")) + list(cfg.spec_batch_target_dir.glob("*.json"))
    logger.info(f"Найдено файлов для обработки: {len(files)} в папке {cfg.spec_batch_target_dir}")

    for file_path in files:
        process_spec_file(file_path, cfg, llm, prompt_builder)
        countdown(5, "Пауза между файлами")


if __name__ == "__main__":
    main()

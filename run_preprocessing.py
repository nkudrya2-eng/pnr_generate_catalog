"""Legacy preprocessing helper. Primary entrypoint is run_auto_pipeline.py."""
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
from main import countdown, safe_generate

FILTER_PROMPT_TEMPLATE = """
Ты — инженер-сметчик. Твоя задача — преобразовать спецификацию в структурированный JSON для ПНР.

ВХОДНЫЕ ДАННЫЕ:
Код проекта: {project_code}
Название: {project_title}
Объект: {site_title}
Исходный список:
{json_data}

ИНСТРУКЦИЯ:
1. Отфильтруй оборудование: оставь только то, что требует ПНР (активное, сложное).
2. Убери мелочевку (кабели, крепеж, трубы, пассивку).
3. Сформируй JSON строго по структуре:

{{
    "project": {{
        "project_code": "{project_code}",
        "project_title": "{project_title}",
        "site_title": "{site_title}",
        "category": "II"
    }},
    "equipment": [
        {{
            "name": "...",
            "model_or_code": "...",
            "quantity": 1,
            "vendor": "...",
            "equipment_type": "other", 
            "priority": 10
        }}
    ]
}}

Не добавляй в equipment[] элементы, которые не подвергаются самостоятельным ПНР-операциям и входят в состав монтажного комплекса или кабельных трасс.
Они не образуют отдельные строки JSON:

не включать КАБЕЛЬНО-ПРОВОДНИКОВАЯ ПРОДУКЦИЯ:
• Все виды кабелей (UTP, КПСВВ, ПВСнг, КЭВВ, силовые, сигнальные, питания) - проверяются как часть цепей/участков
• Провода установочные, гибкие, монтажные
- замки, и прочее

не включать ТРУБОПРОВОДНАЯ АРМАТУРА И КАБЕЛЬНЫЕ ТРАССЫ:
• Трубы ПВХ гофрированные с зондом, двустенные трубы ПНД, металлорукава
• Кабельные каналы ПВХ, короба, лотки
• Клипсы, скобы, сальники, сальниковые уплотнители, крепежи для труб/каналов

не включать МОНТАЖНЫЕ МАТЕРИАЛЫ:
• Кабельные стяжки, хомуты, маркеры, этикетки
• Коннекторы, разъемы (RJ-45, SC, LC и т.п.), патч-корды, соединительные шнуры
• Клеммники, клеммные блоки, перемычки, DIN-рейки
• Диоды, резисторы, конденсаторы, электронные компоненты
• Втулки, шайбы, гайки, болты, саморезы, метизы

не включать КОРПУСА И КРЕПЕЖ:
• Корпуса, панели, крышки, заглушки, кронштейны, опоры, крепления
• Анкерные болты, анкеры, держатели, направляющие, органайзеры
• Уголки, крепления, монтажные пластины

не включать ВСПОМОГАТЕЛЬНОЕ ОБОРУДОВАНИЕ:
• Блоки питания, если не требуют отдельной проверки по паспорту (входят в состав комплекса)
• Программное обеспечение, лицензии (не физические устройства)
• Инструменты, приборы для монтажа (если не подлежат испытаниям как оборудование)

не включать СТАНДАРТНОЕ ЭЛЕКТРООБОРУДОВАНИЕ:
• Автоматические выключатели, рубильники, УЗО, дифавтоматы (если проверяются как часть цепей)
• Шины N/PE, шинные системы
• ВРУ-панели, распределительные коробки (если не имеют собственной методики ПНР)

Исключение: включать только устройства, требующие отдельных ПНР-операций - измерений, проверок, настройки, испытаний, опробования по паспорту/методике производителя.


Верни ТОЛЬКО валидный JSON.
"""

def sanitize_filename(name: str) -> str:
    return re.sub(r'[\\/*?:"<>|]', "_", name).strip()

def extract_project_data(wb: openpyxl.Workbook, filename_stem: str) -> Dict[str, str]:
    """Извлекает данные о проекте из штампа или использует имя файла."""
    data = {
        "project_code": filename_stem, # Fallback
        "project_title": "Не указано",
        "site_title": ""
    }
    
    if "Штампы" in wb.sheetnames:
        ws = wb["Штампы"]
        # P44 - Код проекта
        if ws["P44"].value and str(ws["P44"].value).strip():
            data["project_code"] = str(ws["P44"].value).strip()
        # P46 - Название проекта
        if ws["P46"].value:
            data["project_title"] = str(ws["P46"].value).strip()
        # P49 - Объект (Site)
        if ws["P49"].value:
            data["site_title"] = str(ws["P49"].value).strip()
            
    return data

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
                "code": str(row[3]).strip() if len(row) > 3 and row[3] else "",
                "vendor": str(row[4]).strip() if len(row) > 4 and row[4] else "",
                "qty": row[6] if len(row) > 6 and row[6] else 0
            }
            # Пропускаем явные заголовки разделов (где нет количества)
            if not item["qty"]:
                continue
                
            data.append(item)
        except Exception:
            continue
            
    return data

def process_spec_text(
    source_name: str,
    full_text: str,
    cfg: Config,
) -> bool:
    """Обработка спецификации из сырого текста (PDF)."""
    logger.info(f"--- Препроцессинг текста (PDF): {source_name} ---")
    
    # Пытаемся извлечь имя проекта из текста регуляркой или используем имя файла
    # (Упрощенно берем имя файла, так как парсинг штампа из текста PDF сложнее)
    project_code = Path(source_name).stem
    
    cfg.preprocess_output_dir.mkdir(parents=True, exist_ok=True)
    out_path = cfg.preprocess_output_dir / f"{sanitize_filename(project_code)}.json"

    if out_path.exists():
        logger.info(f"⏩ Файл уже существует, пропуск: {out_path.name}")
        return False

    # Формируем промпт. 
    # Т.к. у нас нет структурированной таблицы, просим LLM саму распарсить текст.
    prompt = FILTER_PROMPT_TEMPLATE.format(
        project_code=project_code,
        project_title="Из PDF",
        site_title="Из PDF",
        json_data=f"RAW PDF TEXT:\n{full_text}" # Подсовываем текст вместо JSON
    )

    logger.info("Фильтрация через Gemini...")
    response = safe_generate(cfg, prompt)
    
    clean_json_str = JsonFinder.extract_first_json(response)
    if not clean_json_str:
        logger.error("LLM не вернула JSON")
        return True

    try:
        parsed = json.loads(clean_json_str)
        # Принудительно ставим код проекта, если LLM не нашла
        if parsed.get("project", {}).get("project_code") in [None, "", "Unknown"]:
             parsed.setdefault("project", {})["project_code"] = project_code

        out_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.success(f"Сохранен очищенный JSON: {out_path.name}")
    except Exception as e:
        logger.error(f"Ошибка сохранения JSON: {e}")
        
    return True

def process_file(xlsx_path: Path, cfg: Config) -> bool:
    logger.info(f"--- Препроцессинг: {xlsx_path.name} ---")
    
    try:
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    except Exception as e:
        logger.error(f"Ошибка открытия XLSX: {e}")
        return False

    project_data = extract_project_data(wb, xlsx_path.stem)

    # Проверка: если выходной JSON уже есть, пропускаем запрос к LLM
    safe_name = sanitize_filename(project_data["project_code"])
    cfg.preprocess_output_dir.mkdir(parents=True, exist_ok=True)
    out_path = cfg.preprocess_output_dir / f"{safe_name}.json"

    # if out_path.exists():
    #     logger.info(f"⏩ Файл уже существует, пропуск: {out_path.name}")
    #     return False

    raw_items = extract_raw_table(wb)
    
    if not raw_items:
        logger.warning(f"Пустая таблица в {xlsx_path.name}")
        return False

    logger.info(f"Проект: {project_data['project_code']}, Позиций: {len(raw_items)}")

    # Формируем промпт
    json_str = json.dumps(raw_items, ensure_ascii=False, indent=2)
    prompt = FILTER_PROMPT_TEMPLATE.format(
        project_code=project_data["project_code"],
        project_title=project_data["project_title"],
        site_title=project_data["site_title"],
        json_data=json_str
    )

    # Запрос к LLM
    logger.info("Фильтрация через Gemini...")
    response = safe_generate(cfg, prompt)
    
    clean_json_str = JsonFinder.extract_first_json(response)
    if not clean_json_str:
        logger.error("LLM не вернула JSON")
        return True

    # Сохранение (путь out_path уже определен выше)
    
    try:
        parsed = json.loads(clean_json_str)
        out_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.success(f"Сохранен очищенный JSON: {out_path.name}")
    except Exception as e:
        logger.error(f"Ошибка сохранения JSON: {e}")
        
    return True

def main():
    cfg = Config.load()
    cfg.use_llm = True # Обязательно для фильтрации

    # Переключаем на младшую модель для ускорения и экономии
    # (gemini-2.3-flash-lite пока нет, используем актуальную 2.0 Flash Lite)
    cfg.gemini_model = "gemini-2.0-flash-lite-preview-02-05"

    files = list(cfg.preprocess_input_dir.glob("*.xlsx"))
    logger.info(f"Найдено файлов: {len(files)} в {cfg.preprocess_input_dir}")
    
    for f in files:
        if f.name.startswith("~$"): continue

        if process_file(f, cfg):
            countdown(120, "Пауза (смена ключа)")

if __name__ == "__main__":
    main()

"""Legacy cable helper. Primary entrypoint is run_auto_pipeline.py."""
import json
import os
import time
from pathlib import Path
import openpyxl
from loguru import logger
from typing import List, Optional
from config import Config
from llm.factory import create_llm
from extractor.json_utils import JsonFinder
from main import countdown, safe_generate

CABLE_PROMPT_TEMPLATE = """
Ты — инженер ПНР. Твоя задача — извлечь данные кабельного журнала из предоставленного текста (Excel) и сформировать JSON для документации.

ВХОДНЫЕ ДАННЫЕ (Excel dump):
{excel_dump}

ИНСТРУКЦИЯ:
1. Найди строки, описывающие кабельные линии (откуда, куда, марка, длина).
2. Сформируй структуру JSON, содержащую разделы "tables" и "summaries".
3. Классифицируй кабели:
   - "is_scs_line": true для витой пары (UTP, FTP, cat.5e, cat.6).
   - "needs_insulation_test": true для силовых кабелей (ВВГ, NYM, КГ).
   - "system": укажи систему (СКС, Электроснабжение, СВН, ЛВС, Оптика).
Большее число чаще всего соответствует длине кабеля
ТРЕБУЕМАЯ СТРУКТУРА JSON:
{{
  "tables": {{
    "cable_journal": [
      {{
        "trace_id": "Обозначение (например, К1.1)",
        "start_point": "Откуда",
        "end_point": "Куда",
        "cable_mark": "Марка (например, UTP 4x2x0.52)",
        "length_m": 15.5,
        "cable_type": "Тип кабеля",
        "pairs_or_cores": 4,
        "notes": ""
      }}
    ],
    "cable_sections": [
      {{
        "id": 1,
        "trace_id": "...",
        "system": "СКС",
        "cable_type": "...",
        "length_m": 15.5,
        "pairs_or_cores": 4,
        "endpoints": "Откуда — Куда",
        "is_scs_line": true,
        "needs_insulation_test": false,
        "rationale": "Витая пара"
      }}
    ]
  }},
  "summaries": {{
      "cable_sections_totals": {{
          "scs_lines": 0,
          "insulation_sections": 0,
          "link_lines": 0,
          "video_coax_lines": 0,
          "optical_lines": 0
      }}
  }}
}}

Верни ТОЛЬКО валидный JSON.
"""

def extract_text_from_xlsx(path: Path) -> str:
    """Читает все ячейки листа в строку для LLM."""
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
        text_lines = []
        for sheet in wb.worksheets:
            text_lines.append(f"--- Лист: {sheet.title} ---")
            for row in sheet.iter_rows(values_only=True):
                # Фильтруем пустые ячейки, собираем строку через |
                row_text = " | ".join([str(c).strip() for c in row if c is not None])
                if row_text:
                    text_lines.append(row_text)
        return "\n".join(text_lines)
    except Exception as e:
        logger.error(f"Ошибка чтения Excel {path}: {e}")
        return ""

def find_target_project_name(projects_dir: Path, cable_stem: str) -> str:
    """
    Ищет имя проекта (имя JSON-файла) в projects_dir, 
    которое соответствует имени файла кабельного журнала.
    """
    if not projects_dir.exists():
        return cable_stem

    # Ищем среди json файлов, исключая служебные
    candidates = [f.stem for f in projects_dir.glob("*.json") 
                  if f.name not in ["package.json", "settings.json", "validated.json"]]
    
    best_match = None
    best_len = 0
    
    # Нормализация: нижний регистр и замена разделителей на пробелы для лучшего матчинга
    cable_norm = cable_stem.lower().replace("_", " ").replace(".", " ")
    
    for proj_name in candidates:
        proj_norm = proj_name.lower().replace("_", " ").replace(".", " ")
        
        # Ищем общий префикс (начало имени)
        common = os.path.commonprefix([cable_norm, proj_norm])
        
        # Если совпадение существенное (>10 символов), считаем это кандидатом
        if len(common) > best_len and len(common) > 10:
            best_len = len(common)
            best_match = proj_name
            
    if best_match:
        logger.info(f"🔗 Сопоставлено: '{cable_stem}' -> Проект '{best_match}'")
        return best_match
        
    logger.warning(f"⚠️ Не найден JSON проекта для '{cable_stem}'. Использую имя файла как есть.")
    return cable_stem

def process_cable_data(
    source_name: str, 
    text_pages: List[str], 
    cfg: Config
) -> bool:
    """Обрабатывает данные кабельного журнала (из Excel или PDF-текста)."""
    logger.info(f"--- Обработка кабельного журнала: {source_name} ---")
    
    # 1. Сначала определяем целевой проект и путь, чтобы проверить существование
    project_name = find_target_project_name(cfg.projects_dir, Path(source_name).stem)
    out_dir = cfg.output_dir / project_name
    out_path = out_dir / "cables_parsed.json"

    if out_path.exists():
        logger.info(f"⏩ Файл уже существует, пропуск: {out_path}")
        return False

    # 2. Подготовка текста
    # Если страниц много, Ollama может подавиться.
    # Для локальной LLM лучше обрабатывать постранично и сливать, 
    # но для начала попробуем отправить всё, если страниц < 10.
    
    full_text = "\n".join(text_pages)
    if not full_text:
         logger.warning("Текст пуст.")
         return False

    prompt = CABLE_PROMPT_TEMPLATE.format(excel_dump=full_text)
    
    logger.info(f"Отправка запроса в LLM ({cfg.service})...")
    response = safe_generate(cfg, prompt)
    
    json_str = JsonFinder.extract_first_json(response)
    if not json_str:
        logger.error("LLM не вернула JSON.")
        return True  # Запрос был, квоту потратили, нужна пауза

    # Создаем папку, если вдруг её нет (хотя find_target ищет по существующим)
    out_dir.mkdir(parents=True, exist_ok=True)
    
    try:
        # Валидация JSON (просто парсинг)
        parsed = json.loads(json_str)
        
        # Сохраняем
        out_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.success(f"JSON сохранен: {out_path}")
        
    except json.JSONDecodeError as e:
        logger.error(f"Ошибка парсинга JSON от LLM: {e}")
        (out_dir / "cables_error.txt").write_text(response, encoding="utf-8")
        
    return True

def process_cable_file(xlsx_path: Path, cfg: Config) -> bool:
    """Обертка для работы с файлами Excel (старый режим)."""
    excel_text = extract_text_from_xlsx(xlsx_path)
    if not excel_text:
        return False
    # Передаем как одну большую страницу
    return process_cable_data(xlsx_path.name, [excel_text], cfg)


def main():
    cfg = Config.load()
    cfg.use_llm = True
    # Используем быструю модель
    cfg.gemini_model = "gemini-2.5-flash"

    files = list(cfg.cables_input_dir.glob("*.xlsx"))
    logger.info(f"Найдено файлов кабельных журналов: {len(files)} в {cfg.cables_input_dir}")

    for f in files:
        if f.name.startswith("~$"): continue

        if process_cable_file(f, cfg):
            countdown(60, "Пауза между файлами")

if __name__ == "__main__":
    main()

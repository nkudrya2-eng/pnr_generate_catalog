import json
import time
from pathlib import Path
import openpyxl
from loguru import logger

from config import Config
from llm.factory import create_llm
from extractor.json_utils import JsonFinder
from main import countdown

# Пути
INPUT_DIR = Path(r"c:\temp\2\temp\cables")
OUTPUT_BASE_DIR = Path(r"c:\temp\2\Output")

# Ключи API
API_KEYS = [
    "AIzaSyBoRPAe3T5Ve4FyNSJxei9gu8F_FoTCq4w",
    "AIzaSyDaKxuVoacZ3zgU1iBwEQS_RCFb01WyD0k",
    "AIzaSyAxCF8Lg7MVsXPNsYg8BokLH1Y7cqUUyik",
]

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

def process_cable_file(xlsx_path: Path, cfg: Config, llm):
    logger.info(f"--- Обработка кабельного журнала: {xlsx_path.name} ---")
    
    excel_text = extract_text_from_xlsx(xlsx_path)
    if not excel_text:
        logger.warning("Файл пуст или не прочитан.")
        return

    prompt = CABLE_PROMPT_TEMPLATE.format(excel_dump=excel_text)
    
    logger.info("Отправка запроса в Gemini...")
    response = llm.generate(prompt)
    
    json_str = JsonFinder.extract_first_json(response)
    if not json_str:
        logger.error("Gemini не вернула JSON.")
        return

    # Определяем папку вывода: c:\temp\2\Output\{ИмяФайлаБезРасширения}
    project_name = xlsx_path.stem
    out_dir = OUTPUT_BASE_DIR / project_name
    out_dir.mkdir(parents=True, exist_ok=True)
    
    out_path = out_dir / "cables_parsed.json"
    
    try:
        # Валидация JSON (просто парсинг)
        parsed = json.loads(json_str)
        
        # Сохраняем
        out_path.write_text(json.dumps(parsed, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.success(f"JSON сохранен: {out_path}")
        
    except json.JSONDecodeError as e:
        logger.error(f"Ошибка парсинга JSON от LLM: {e}")
        (out_dir / "cables_error.txt").write_text(response, encoding="utf-8")

def main():
    cfg = Config.load()
    cfg.use_llm = True
    # Используем быструю модель
    cfg.gemini_model = "gemini-2.0-flash-lite-preview-02-05"

    files = list(INPUT_DIR.glob("*.xlsx"))
    logger.info(f"Найдено файлов кабельных журналов: {len(files)} в {INPUT_DIR}")

    for i, f in enumerate(files):
        if f.name.startswith("~$"): continue

        # Ротация ключей
        current_key = API_KEYS[i % len(API_KEYS)]
        cfg.gemini_api_key = current_key
        logger.info(f"🔑 Ключ [{i % len(API_KEYS) + 1}/{len(API_KEYS)}]: ...{current_key[-6:]}")
        
        llm = create_llm(cfg)
        
        process_cable_file(f, cfg, llm)
        
        countdown(60, "Пауза между файлами")

if __name__ == "__main__":
    main()
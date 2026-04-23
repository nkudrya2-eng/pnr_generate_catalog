"""Legacy cable helper. Primary entrypoint is run_auto_pipeline.py."""
import json
import time
from pathlib import Path
from loguru import logger
from typing import List, Optional

from cable_processing import (
    CABLE_PROMPT_TEMPLATE,
    extract_excel_dump,
    find_target_project_name,
    try_build_cable_json_from_excel,
)
from config import Config
from extractor.json_utils import JsonFinder
from main import countdown, safe_generate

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
    project_name = find_target_project_name(cfg.projects_dir, xlsx_path.stem)
    out_dir = cfg.output_dir / project_name
    out_path = out_dir / "cables_parsed.json"
    deterministic_payload = try_build_cable_json_from_excel(xlsx_path, project_code=project_name)
    if deterministic_payload is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(deterministic_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.success(f"JSON сохранен детерминированным парсером: {out_path}")
        return False

    excel_text = extract_excel_dump(xlsx_path)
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

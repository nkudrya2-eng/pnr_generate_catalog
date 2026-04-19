# main.py
"""Compatibility pipeline. Preferred entrypoint is run_auto_pipeline.py."""
from __future__ import annotations

"""Entry point for XLSX -> JSON -> PNR generation pipeline."""

import json
import time
import sys
from pathlib import Path
from typing import Mapping, Optional, Tuple, Any

from loguru import logger

from config import Config
from extractor.excel import ExcelTextExtractor
from extractor.json_utils import JsonFinder
from llm.factory import create_llm
from prompt.builder import PromptBuilder
from renderer.render_pnr import render_pnr_for_object
from _tools.vakidate_merged_json import merge_files

CABLES_JSON_NAME = "cables_parsed.json"
VALIDATED_JSON_NAME = "validated.json"


def safe_generate(cfg: Config, prompt: str) -> str:
    """
    Generates text using LLM with robust error handling and API key rotation.
    If all keys are exhausted (429/Quota), sleeps for 1 hour and retries.
    """
    # Если это не Gemini или нет списка ключей, работаем по-старому (одна попытка)
    if cfg.service.lower() != "gemini" or not cfg.gemini_api_keys:
        llm = create_llm(cfg)
        return llm.generate(prompt)

    keys = cfg.gemini_api_keys
    current_key_idx = 0
    
    # Пытаемся начать с текущего ключа, если он есть в списке
    if cfg.gemini_api_key in keys:
        current_key_idx = keys.index(cfg.gemini_api_key)

    attempts = 0
    
    while True:
        current_key = keys[current_key_idx]
        # Настраиваем конфиг на конкретный ключ для фабрики
        cfg.gemini_api_key = current_key
        # Принудительно оставляем только текущий ключ в списке, чтобы GeminiLLM не ротировал их сам
        cfg.gemini_api_keys = [current_key]
        
        try:
            llm = create_llm(cfg)
            return llm.generate(prompt)
        except Exception as e:
            error_msg = str(e)
            # Проверяем, связана ли ошибка с квотой (429)
            if "429" in error_msg or "Quota" in error_msg or "Resource" in error_msg:
                logger.warning(f"⚠️ Ключ ...{current_key[-6:]} исчерпан! Переключаюсь на следующий...")
                current_key_idx = (current_key_idx + 1) % len(keys)
                attempts += 1
                
                # Если прошли полный круг по ключам
                if attempts > 0 and attempts % len(keys) == 0:
                    logger.error("🛑 Все ключи исчерпаны! Спим 1 час...")
                    countdown(3600, "Ожидание квоты")
                    # После сна продолжаем с следующего ключа (или того же)
                else:
                    time.sleep(1)  # Короткая пауза перед сменой
                continue
            else:
                # Если ошибка другая (например, нет интернета), то нет смысла менять ключ
                logger.error(f"❌ AI Critical Error: {e}")
                return ""  # Возвращаем пустую строку как признак ошибки


def countdown(seconds: int, label: str) -> None:
    """Simple console countdown to throttle/sequence processing."""
    if seconds <= 0:
        return
    for i in range(seconds, 0, -1):
        sys.stdout.write(f"\r{label} {i} сек...")
        sys.stdout.flush()
        time.sleep(1)
    sys.stdout.write("\r" + " " * (len(label) + 10) + "\r")  # Очистка строки


def collect_full_text(sheets: Mapping[str, list[str]]) -> str:
    """Flattens extracted sheet text into a single promptable string."""
    lines: list[str] = []
    for sheet_name, sheet_lines in sheets.items():
        lines.append(f"=== Лист: {sheet_name} ===")
        lines.extend(sheet_lines)
        lines.append("")
    return "\n".join(lines)


def save_extraction_artifacts(out_dir: Path, full_text: str, sheets: Mapping[str, list[str]]) -> None:
    """Stores raw extraction outputs for debugging and reuse."""
    (out_dir / "full_text.txt").write_text(full_text, encoding="utf-8")
    (out_dir / "full_text.json").write_text(
        json.dumps(sheets, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def try_parse_json(text: str) -> Tuple[Optional[dict], Optional[str]]:
    """Возвращает (obj, error). Если не распарсилось — obj=None и error=str."""
    try:
        return json.loads(text), None
    except json.JSONDecodeError as e:
        return None, f"{e.msg} at line {e.lineno}, col {e.colno} (char {e.pos})"


def write_json(path: Path, obj: object) -> None:
    """Writes JSON with UTF-8 and indentation."""
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def normalize_and_write_json(out_path: Path, json_text: str, *, debug_dump_path: Optional[Path] = None) -> bool:
    """
    Гарантирует, что на диск пишется валидный JSON (pretty-printed).
    Если json_text невалиден — сохраняет диагностику и возвращает False.
    """
    obj, err = try_parse_json(json_text)
    if obj is not None:
        write_json(out_path, obj)
        return True

    # попытка "починить" — вдруг внутри есть несколько блоков, кодфенсы и т.п.
    extracted = JsonFinder.extract_first_json(json_text) or ""
    if extracted and extracted != json_text:
        obj2, err2 = try_parse_json(extracted)
        if obj2 is not None:
            write_json(out_path, obj2)
            return True
        err = err2 or err

    # диагностика
    if debug_dump_path:
        debug_dump_path.write_text(json_text, encoding="utf-8")

    (out_path.parent / f"{out_path.name}.error.txt").write_text(
        f"JSON is invalid: {err}\nSaved raw at: {debug_dump_path.name if debug_dump_path else 'N/A'}\n",
        encoding="utf-8",
    )
    logger.error(f"Невалидный JSON для {out_path.name}: {err}")
    return False


def generate_validated_json_via_llm(
    out_dir: Path,
    prompt_builder: PromptBuilder,
    cfg: Config,
    full_text: str,
    source_filename: str,
) -> Optional[Path]:
    """Requests JSON from LLM, validates, and saves it to validated.json."""
    prompt = prompt_builder.build(full_text, source_filename)
    (out_dir / "used_prompt.txt").write_text(prompt, encoding="utf-8")

    raw_response = safe_generate(cfg, prompt)

    extracted = JsonFinder.extract_first_json(raw_response)
    if not extracted:
        (out_dir / "raw_response.txt").write_text(raw_response, encoding="utf-8")
        logger.warning("JSON не найден в ответе LLM")
        return None

    validated_path = out_dir / VALIDATED_JSON_NAME

    # ВАЖНО: не пишем мусор в validated.json — сначала валидируем/нормализуем
    debug_raw = out_dir / "validated_invalid.json.txt"
    ok = normalize_and_write_json(validated_path, extracted, debug_dump_path=debug_raw)
    if not ok:
        # сохраним полный ответ LLM для разбора
        (out_dir / "raw_response.txt").write_text(raw_response, encoding="utf-8")
        return None

    logger.info("✓ JSON получен и записан как валидный validated.json")
    return validated_path


def get_existing_validated_json(out_dir: Path) -> Optional[Path]:
    """Loads existing validated.json and tries to recover if it is malformed."""
    validated_path = out_dir / VALIDATED_JSON_NAME
    if not validated_path.exists():
        logger.warning("use_llm=False, но validated.json отсутствует — пропуск")
        return None

    # проверка валидности существующего файла (чтобы не падать в merge_files)
    raw = validated_path.read_text(encoding="utf-8")
    obj, err = try_parse_json(raw)
    if obj is not None:
        return validated_path

    # попытка извлечь корректный JSON из файла (если там мусор/обрамления)
    extracted = JsonFinder.extract_first_json(raw) or ""
    if extracted:
        ok = normalize_and_write_json(
            validated_path,
            extracted,
            debug_dump_path=out_dir / "validated_invalid.json.txt",
        )
        if ok:
            logger.warning("validated.json был невалиден — перезаписал исправленной версией (после extract_first_json)")
            return validated_path

    (out_dir / "validated_invalid.json.error.txt").write_text(
        f"Existing validated.json is invalid: {err}\n",
        encoding="utf-8",
    )
    logger.error(f"validated.json невалиден: {err}")
    return None


def merge_cables_if_present(validated_path: Path, out_dir: Path) -> bool:
    """Merges cables_parsed.json into validated.json when present."""
    cables_path = out_dir / CABLES_JSON_NAME
    if not cables_path.exists():
        logger.warning(f"⚠ {CABLES_JSON_NAME} не найден — слияние пропущено")
        return False

    # cables может быть кривым
    cables_raw = cables_path.read_text(encoding="utf-8")
    cables_obj, cables_err = try_parse_json(cables_raw)
    if cables_obj is None:
        (out_dir / "cables_invalid.json.error.txt").write_text(
            f"{CABLES_JSON_NAME} is invalid: {cables_err}\n",
            encoding="utf-8",
        )
        logger.error(f"{CABLES_JSON_NAME} невалиден: {cables_err} — merge пропущен")
        return False

    logger.info(f"→ Найден {CABLES_JSON_NAME}, выполняю слияние...")
    try:
        # ВАЖНО: merge_files должен делать validate и вернуть путь merged
        merged_path_str = merge_files(str(validated_path), str(cables_path), do_validate=True)
        merged_path = Path(merged_path_str)

        # 🔥 КЛЮЧ: чтобы дальнейшая обработка не “по-старому”
        # перезаписываем validated.json содержимым merged
        validated_path.write_text(merged_path.read_text(encoding="utf-8"), encoding="utf-8")

        logger.info("✓ validated.json обновлён после слияния (из validated_merged.json)")
        return True
    except Exception:
        logger.exception("❌ Ошибка слияния JSON")
        return False

def process_input_file(
    cfg: Config,
    file_path: Path,
    extractor: ExcelTextExtractor,
    prompt_builder: PromptBuilder,
) -> None:
    """Processes a single file (XLSX or JSON) into validated JSON and rendered documents."""
    logger.info(f"--- Обработка {file_path.name} ---")

    out_dir = cfg.output_dir / file_path.stem
    out_dir.mkdir(parents=True, exist_ok=True)

    if cfg.use_llm:
        full_text = ""
        
        if file_path.suffix.lower() == ".xlsx":
            sheets = extractor.extract(file_path)
            if not sheets:
                logger.warning("Нет данных в Excel файле.")
                return
            full_text = collect_full_text(sheets)
            save_extraction_artifacts(out_dir, full_text, sheets)
            
        elif file_path.suffix.lower() == ".json":
            # Если на вход пришел JSON (результат препроцессинга), используем его как контекст
            try:
                raw_json = file_path.read_text(encoding="utf-8")
                # Можно валидировать, что это JSON, но LLM разберется
                full_text = f"PRE-FILTERED DATA SOURCE: {file_path.name}\n\n{raw_json}"
                (out_dir / "source_input.txt").write_text(full_text, encoding="utf-8")
            except Exception as e:
                logger.error(f"Ошибка чтения входного JSON: {e}")
                return

        validated_path = generate_validated_json_via_llm(
            out_dir=out_dir,
            prompt_builder=prompt_builder,
            cfg=cfg,
            full_text=full_text,
            source_filename=file_path.name,
        )
        if not validated_path:
            return
    else:
        validated_path = get_existing_validated_json(out_dir)
        if not validated_path:
            return

    merge_cables_if_present(validated_path, out_dir)

    logger.info(f"→ Генерация ПНР для {out_dir.name}...")
    render_pnr_for_object(out_dir)

1
def main() -> None:
    """Main batch runner for XLSX files in cfg.base_dir."""
    cfg = Config.load()

    cfg.output_dir.mkdir(parents=True, exist_ok=True)
    logger.add(cfg.output_dir / "process.log")

    extractor = ExcelTextExtractor()
    prompt_builder = PromptBuilder(cfg.prompt_file, cfg.schema_json, cfg.service)

    countdown(cfg.initial_delay_sec, "Старт через")

    # Собираем и XLSX и JSON, но фильтруем служебные JSON
    all_files = []
    ignored_names = {CABLES_JSON_NAME, VALIDATED_JSON_NAME, "package.json", "settings.json"}
    
    for f in cfg.base_dir.glob("*.*"):
        if f.name in ignored_names:
            continue
        if f.name.endswith(".error.txt"):
            continue
        if f.suffix.lower() in [".xlsx", ".json"]:
            all_files.append(f)

    logger.info(f"Найдено файлов для обработки: {len(all_files)}")

    # Убедимся, что ключи загружены в список для safe_generate
    if not cfg.gemini_api_keys and cfg.gemini_api_key:
        cfg.gemini_api_keys = [k.strip() for k in cfg.gemini_api_key.split(",") if k.strip()]

    for file_path in all_files:
        process_input_file(
            cfg=cfg,
            file_path=file_path,
            extractor=extractor,
            prompt_builder=prompt_builder,
        )
        countdown(cfg.per_file_delay_sec, "Пауза")

    logger.info("Готово.")


if __name__ == "__main__":
    main()

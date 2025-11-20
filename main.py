# main.py
from config import Config
from loguru import logger
from pathlib import Path

from extractor.excel import ExcelTextExtractor
from extractor.json_utils import JsonFinder
from prompt.builder import PromptBuilder
from llm.factory import create_llm
from renderer.render_pnr import render_pnr_for_object
import time
import json


def main():
    cfg = Config.load()

    logger.add(cfg.output_dir / "process.log")

    extractor = ExcelTextExtractor()
    prompt_builder = PromptBuilder(cfg.prompt_file, cfg.schema_json)
    llm = create_llm(cfg)

    # Начальный таймер
    if cfg.initial_delay_sec > 0:
        for i in range(cfg.initial_delay_sec, 0, -1):
            print(f"\rСтарт через {i} сек...", end="", flush=True)
            time.sleep(1)
        print()

    xlsx_files = list(cfg.base_dir.glob("*.xlsx"))
    logger.info(f"Найдено XLSX файлов: {len(xlsx_files)}")

    for xlsx_path in xlsx_files:
        logger.info(f"--- Обработка {xlsx_path.name} ---")

        out_dir = cfg.output_dir / xlsx_path.stem
        out_dir.mkdir(parents=True, exist_ok=True)

        sheets = extractor.extract(xlsx_path)
        if not sheets:
            logger.warning("Нет данных в файле.")
            continue

        # Собираем полный текст
        full_text_lines = []
        for sheet, lines in sheets.items():
            full_text_lines.append(f"=== Лист: {sheet} ===")
            full_text_lines.extend(lines)
            full_text_lines.append("")

        full_text = "\n".join(full_text_lines)

        # Сохраняем raw
        (out_dir / "full_text.txt").write_text(full_text, encoding="utf-8")
        (out_dir / "full_text.json").write_text(
            json.dumps(sheets, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )

        # Строим промпт
        prompt = prompt_builder.build(full_text, xlsx_path.name)
        (out_dir / "used_prompt.txt").write_text(prompt, encoding="utf-8")

        # Посылаем в LLM
        raw_response = llm.generate(prompt)

        # Пытаемся вытащить JSON
        extracted = JsonFinder.extract_first_json(raw_response)

        if extracted:
            (out_dir / "validated.json").write_text(extracted, encoding="utf-8")
            print("✓ JSON получен")
            print(f"→ Генерация ПНР для {out_dir.name}...")
            render_pnr_for_object(out_dir)
        else:
            (out_dir / "raw_response.txt").write_text(raw_response, encoding="utf-8")
            print("⚠ JSON не найден")

        # Пауза между файлами
        if cfg.per_file_delay_sec > 0:
            for i in range(cfg.per_file_delay_sec, 0, -1):
                print(f"\rПауза {i} сек...", end="", flush=True)
                time.sleep(300)
            print()

    logger.info("Готово.")



if __name__ == "__main__":
    main()

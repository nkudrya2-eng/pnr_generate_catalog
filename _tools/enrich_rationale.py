import json
import sys
import time
from pathlib import Path
from loguru import logger
from google import genai
from google.genai import types

# Добавляем корень проекта в путь
sys.path.append(str(Path(__file__).resolve().parent.parent))

from config import Config
from extractor.json_utils import JsonFinder

# Конфигурация модели
SMART_MODEL = "gemini-3-flash-preview"


def load_json(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


def enrich_rationale_for_folder(folder_path: Path):
    folder_path = Path(folder_path)
    json_path = folder_path / "validated.json"
    text_path = folder_path / "full_text.txt"

    if not json_path.exists():
        logger.error(f"JSON не найден: {json_path}")
        return

    full_text = text_path.read_text(encoding="utf-8") if text_path.exists() else "Характеристики отсутствуют"
    data = load_json(json_path)

    calc_table = data.get("tables", {}).get("calc_4_1", [])
    if not calc_table:
        logger.warning("Таблица 'calc_4_1' пуста или отсутствует.")
        return

    # Подготовка краткого списка для промпта
    items_preview = [{"n": r.get("n"), "item": r.get("item"), "ki": r.get("ki"), "ku": r.get("ku")} for r in calc_table]

    # Используем .format() вместо f-строк, чтобы избежать конфликтов со скобками в JSON
    # ВАЖНО: {ki} и {ku} экранированы как {{ki}} и {{ku}}, чтобы .format() их игнорировал
    prompt_template = """Ты — ведущий инженер ПНР. Твоя задача — написать обоснование (rationale) для коэффициентов Ki и Ku.

ПРИНЦИП ОБОСНОВАНИЯ (коротко):
Объясни физический или логический смысл каналов. Например: "По числу портов", "По количеству матриц", "Для пассивного оборудования каналы не формируются".

ПРАВИЛА:
- Камера -> "1 видеоканал на 1 матрицу"
- Коммутатор -> "Ki={{ki}}, Ku={{ku}}: по числу портов и управлению"
- Шкаф/SFP -> "Ki=0, Ku=0: пассивное оборудование"

ДОКУМЕНТАЦИЯ:
{context}

ОБОРУДОВАНИЕ ДЛЯ ОБРАБОТКИ:
{items}

ОТВЕТЬ СТРОГО В JSON ФОРМАТЕ.
Пример структуры ответа (верни заполненные данные):
{{
    "calc_4_1": [
        {{
            "n": 10,
            "item": "Пример оборудования",
            "qty": 1,
            "rationale": "Краткое обоснование здесь",
            "ki": 1,
            "ku": 0
        }}
    ]
}}
"""
    prompt = prompt_template.format(
        context=full_text[:30000],
        items=json.dumps(items_preview, ensure_ascii=False, indent=2)
    )

    # Загружаем конфиг и ключи
    cfg = Config.load()
    if not cfg.gemini_api_keys:
        logger.error("API ключи не найдены в config.")
        return

    # Пробуем ключи по очереди
    response_text = None
    for api_key in cfg.gemini_api_keys:
        try:
            client = genai.Client(api_key=api_key)
            logger.info(f"Запрос к {SMART_MODEL} (Ключ: {api_key[:10]}...)")

            response = client.models.generate_content(
                model=SMART_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction="Ты — эксперт ПНР. Возвращай только чистый JSON массив.",
                    temperature=0.1
                )
            )
            response_text = response.text
            if response_text:
                break
        except Exception as e:
            logger.warning(f"Ошибка ключа {api_key[:10]}: {e}")
            continue

    if not response_text:
        logger.error("Не удалось получить ответ ни от одного ключа.")
        return

    # Сохраняем сырой ответ для отладки
    (folder_path / "rationale_response_raw.txt").write_text(response_text, encoding="utf-8")

    # Парсим JSON
    extracted_json = JsonFinder.extract_first_json(response_text)
    try:
        raw_data = json.loads(extracted_json)
        
        # --- УЛУЧШЕННАЯ ЛОГИКА ИЗВЛЕЧЕНИЯ СПИСКА ---
        updates = []
        if isinstance(raw_data, list):
            updates = raw_data
        elif isinstance(raw_data, dict):
            # Ищем ключ, который содержит список
            for key, value in raw_data.items():
                if isinstance(value, list):
                    updates = value
                    break
            # Если список не найден, возможно сам dict это одна запись (маловероятно, но для надежности)
            if not updates and "n" in raw_data:
                updates = [raw_data]
        
        if not updates:
            logger.warning("Не удалось найти список обновлений в ответе LLM.")
            return

        # Создаем карту обновлений, приводя ключи к строке для надежности
        updates_map = {str(u["n"]): u["rationale"] for u in updates if "n" in u and "rationale" in u}
        logger.info(f"Найдено {len(updates_map)} обновлений в ответе LLM.")
        
    except Exception as e:
        logger.error(f"Ошибка парсинга JSON: {e}")
        return

    # Применяем обновления
    updated_count = 0
    for row in calc_table:
        n = str(row.get("n")) # Приводим к строке для сравнения
        if n in updates_map:
            row["rationale"] = updates_map[n]
            updated_count += 1

    # Сохраняем результат
    data["tables"]["calc_4_1"] = calc_table
    save_json(json_path, data)
    logger.info(f"Обновлено позиций: {updated_count} в {json_path}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        target_dir = Path(sys.argv[1])
        enrich_rationale_for_folder(target_dir)
    else:
        # Тестовый путь (исправь под себя)
        test_dir = Path(r"c:\temp\2\Output\2023-02-01-КСБ")
        if test_dir.exists():
            enrich_rationale_for_folder(test_dir)
        else:
            print("Укажите путь к папке: python enrich_rationale.py <path>")
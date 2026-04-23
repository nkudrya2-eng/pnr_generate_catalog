"""Primary production entrypoint for the PNR pipeline."""
import argparse
import csv
import json
import os
import random
import shutil
import time
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable
from urllib import error as urllib_error
from urllib import request as urllib_request
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo
from loguru import logger

# --- ИМПОРТЫ ПРОЕКТА ---
# Убедись, что пути корректны
from config import Config
from llm.gemini_client_2 import GeminiLLM
from llm.ollama_client import OllamaLLM
from llm.openrouter_client import OpenRouterLLM
from cable_processing import build_empty_cable_payload, try_build_cable_json_from_excel
from extractor.json_utils import JsonFinder
from extractor.excel import ExcelTextExtractor
from _tools.enrich_rationale import enrich_rationale_for_folder
from renderer.render_pnr import render_pnr_for_object
from _tools.validate_merged_json import merge_files

# --- КОНФИГУРАЦИЯ ПО УМОЛЧАНИЮ ---
_APP_DEFAULTS = Config.load()
DEFAULT_WATCH_DIR = _APP_DEFAULTS.watch_dir
DEFAULT_OUTPUT_BASE = _APP_DEFAULTS.output_dir
DEFAULT_PROCESSED_DIR = _APP_DEFAULTS.processed_dir
DEFAULT_ERROR_DIR = _APP_DEFAULTS.error_dir

# --- LLM ПО УМОЛЧАНИЮ ---
DEFAULT_LLM_PROVIDER = "openrouter"
DEFAULT_MODEL_EQUIPMENT = "openrouter/elephant-alpha"
DEFAULT_MODEL_CABLES = "openrouter/elephant-alpha"
DEFAULT_MODEL_MAIN = "openrouter/elephant-alpha"
DEFAULT_MODEL_RATIONALE = "openrouter/elephant-alpha"

# --- РУЧНЫЕ НАСТРОЙКИ ДЛЯ ЗАПУСКА ЧЕРЕЗ IDE (Run) ---
# Если True, эти значения перезапишут аргументы CLI.
USE_SCRIPT_RUN_SETTINGS = True  # True / False  <-----использовать настройки ниже вместо CLI-аргументов
SCRIPT_MODE = "once"  # once / file  <-----once = обработать всю папку и завершиться, file = обработать только SCRIPT_FILES
SCRIPT_FILES: list[str] = []  # для mode=file, например [r"c:\temp\3\pdf\input.pdf"]

SCRIPT_ACTION = "full"  # full / render / skip  <-----full = полный цикл, render = только рендер из готового JSON, skip = пропустить файл
SCRIPT_INTERACTIVE = False  # True / False  <-----спрашивать действие/страницы вручную в консоли
SCRIPT_MOVE_SOURCE_FILES = True  # True / False  <-----перемещать исходные файлы в Processed после успешной обработки
SCRIPT_QUEUE_STRATEGY = "size_asc"  # name / size_asc / size_desc / mtime  <-----порядок обработки файлов
SCRIPT_REBUILD_NO_LLM = True  # True / False  <-----пересобрать результат без запросов к LLM из существующих JSON
SCRIPT_REASK_CABLES = True  # True / False  <-----повторно спросить только кабельный журнал
SCRIPT_SKIP_CABLES = False  # True / False  <-----полностью отключить поиск и опрос кабельного журнала

# SCRIPT_LLM_PROVIDER = "openrouter"  # gemini / openrouter / ollama
# SCRIPT_MODEL_EQUIPMENT = "openrouter/elephant-alpha"
# SCRIPT_MODEL_CABLES = "openrouter/elephant-alpha"
# SCRIPT_MODEL_MAIN = "z-ai/glm-4.5-air:free"
# SCRIPT_MODEL_RATIONALE = "openrouter/elephant-alpha"
# Альтернатива (бесплатная): z-ai/glm-4.5-air:free

# Gemini профиль (закомментирован, для быстрого возврата):
SCRIPT_LLM_PROVIDER = "gemini"  # gemini / openrouter / ollama  <-----основной LLM-провайдер
SCRIPT_MODEL_EQUIPMENT = "gemini-3.1-flash-lite-preview"  # <-----модель для анализа оборудования
SCRIPT_MODEL_CABLES = "gemini-3.1-flash-lite-preview"  # <-----модель для анализа кабельного журнала
SCRIPT_MODEL_MAIN = "gemini-3-flash-preview"  # <-----старшая модель для финального validated.json
SCRIPT_MODEL_RATIONALE = "gemini-3-flash-preview"  # <-----резерв под обогащение rationale

# Запасные модели на случай лимитов/ошибок (по желанию)
SCRIPT_FALLBACK_MODELS_EQUIPMENT: tuple[str, ...] = ("z-ai/glm-4.5-air:free",)  # <-----fallback после Gemini для equipment
SCRIPT_FALLBACK_MODELS_CABLES: tuple[str, ...] = ("z-ai/glm-4.5-air:free",)  # <-----fallback после Gemini для cables
SCRIPT_FALLBACK_MODELS_MAIN: tuple[str, ...] = ("z-ai/glm-4.5-air:free",)  # <-----fallback после Gemini для main

# Ограничение частоты и ретраи для LLM
SCRIPT_LLM_MIN_INTERVAL_SEC = 180.0  # <-----минимальная пауза между LLM-запросами в секундах
SCRIPT_LLM_MAX_RETRIES_PER_MODEL = 3  # <-----сколько раз повторять одну и ту же модель
SCRIPT_LLM_BACKOFF_SEC = 3.0  # <-----начальная пауза перед повторной попыткой
SCRIPT_LLM_BACKOFF_MULTIPLIER = 1.8  # <-----во сколько раз увеличивать паузу ретрая
SCRIPT_USE_FIRST_START_DELAY = False  # True / False  <-----ждать первого запуска по времени ниже
SCRIPT_FIRST_START_TZ = "Asia/Yakutsk"  # <-----таймзона первого отложенного запуска
SCRIPT_FIRST_START_HOUR = 2  # <-----час первого отложенного запуска
SCRIPT_FIRST_START_MINUTE = 0  # <-----минута первого отложенного запуска
JOURNAL_DIR_NAME = "_journal"
JOURNAL_CSV_NAME = "pipeline_runs.csv"
JOURNAL_JSONL_NAME = "pipeline_runs.jsonl"
JOURNAL_WEBHOOK_ENV = "PIPELINE_JOURNAL_WEBHOOK_URL"


@dataclass
class PipelineSettings:
    watch_dir: Path = DEFAULT_WATCH_DIR
    output_base: Path = DEFAULT_OUTPUT_BASE
    processed_dir: Path = DEFAULT_PROCESSED_DIR
    error_dir: Path = DEFAULT_ERROR_DIR
    poll_interval: int = 5
    move_source_files: bool = True


@dataclass
class RunOptions:
    action: str = "full"
    interactive: bool = True
    spec_pages: str | None = None
    cable_pages: str | None = None
    spec_sheets: str | None = None
    cable_sheets: str | None = None
    force_cables_regen: bool = False
    rebuild_no_llm: bool = False
    reask_cables: bool = False
    skip_cables: bool = False
    llm_provider: str = DEFAULT_LLM_PROVIDER
    model_equipment: str = DEFAULT_MODEL_EQUIPMENT
    model_cables: str = DEFAULT_MODEL_CABLES
    model_main: str = DEFAULT_MODEL_MAIN
    model_rationale: str = DEFAULT_MODEL_RATIONALE
    model_equipment_fallbacks: tuple[str, ...] = ()
    model_cables_fallbacks: tuple[str, ...] = ()
    model_main_fallbacks: tuple[str, ...] = ()
    llm_min_interval_sec: float = 180.0
    llm_max_retries_per_model: int = 3
    llm_backoff_sec: float = 3.0
    llm_backoff_multiplier: float = 1.8
    queue_strategy: str = "name"

# --- ТВОИ ПРОМПТЫ (БЕЗ ИЗМЕНЕНИЙ) ---
PROMPT_EQUIPMENT = """
Ты — инженер-сметчик. Твоя задача — преобразовать спецификацию в структурированный JSON для ПНР.

ВХОДНЫЕ ДАННЫЕ:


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

PROMPT_CABLES = """
Ты — эксперт по кабельным журналам.
Твоя задача: извлечь данные о кабельных линиях из текста.

ИНСТРУКЦИЯ:
1. Найди строки, описывающие кабельные линии.
обрати внимание на столбец "Наименование и номер кабеля по кабельному журналу или исполнительной схеме" если есть
2. Заполни JSON.
3. ВАЖНО ПО ТИПАМ ДАННЫХ:
   - "length_m": ОБЯЗАТЕЛЬНО число (например 15.5, а не "15.5"). Если длины нет — ставь 0.
   - "pairs_or_cores": ОБЯЗАТЕЛЬНО целое число.
   - "is_scs_line" и "needs_insulation_test": ОБЯЗАТЕЛЬНО true или false (без кавычек).
   - Все строковые поля должны быть заполнены (пустая строка "", если нет данных), но не null.
   - если нет trace_id или start_point  пропускаем
   
запись кабеля обычно имеет вид
S3.15.1.02.05 SSW.8.1.1-2 VCI.8.1.1.2.1 NTSS-OUT-FTP4-5e-LSZH(T)-BL 12 7 1 1 1 21 Ethernet
где
S3.15.1.02.05 - trace_id
SSW.8.1.1-2 - start_point
VCI.8.1.1.2.1 - end_point
NTSS-OUT-FTP4-5e-LSZH(T)-BL - cable_mark
12 7 1 1 1  - лишнее 
21 - length_m (самое большое число)
Ethernet - cable_type


ШАБЛОН ОТВЕТА (заполни этот JSON реальными данными):
{{
  "tables": {{
    "cable_journal": [
      {{
        "trace_id": "K1.1",
        "start_point": "Откуда",
        "end_point": "Куда",
        "cable_mark": "UTP",
        "length_m": 0.0,
        "cable_type": "Информационный",
        "pairs_or_cores": 0,
        "notes": ""
      }}
    ],
    "cable_sections": [
      {{
        "id": 1,
        "trace_id": "K1.1",
        "system": "СКС",
        "cable_type": "UTP",
        "length_m": 0.0,
        "pairs_or_cores": 0,
        "endpoints": "Откуда-Куда",
        "is_scs_line": false,
        "needs_insulation_test": false,
        "rationale": "Обоснование"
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

Верни ТОЛЬКО JSON. Без комментариев и markdown.
"""
# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ---

def extract_text_from_pdf(pdf_path: Path, page_range=None) -> str:
    """
    Извлечение текста через pdfplumber.
    page_range: список номеров страниц (0-based) для извлечения. Если None, извлекает все.
    """
    try:
        import pdfplumber
        text = ""
        with pdfplumber.open(pdf_path) as pdf:
            # Определяем страницы для извлечения
            if page_range:
                pages_to_extract = [pdf.pages[i] for i in page_range if 0 <= i < len(pdf.pages)]
            else:
                pages_to_extract = pdf.pages

            for page in pages_to_extract:
                page_text = page.extract_text()
                if page_text:
                    # Фильтрация совсем коротких строк
                    lines = page_text.split('\n')
                    filtered_lines = [line for line in lines if len(line.strip()) >= 4]
                    text += "\n".join(filtered_lines) + "\n"
        return text
    except ImportError:
        logger.error("pdfplumber не установлен. Выполни: pip install pdfplumber")
        return ""
    except Exception as e:
        logger.error(f"Ошибка чтения PDF {pdf_path}: {e}")
        return ""


def get_first_page_text(pdf_path: Path) -> str:
    try:
        import pdfplumber
        with pdfplumber.open(pdf_path) as pdf:
            if len(pdf.pages) > 0:
                return pdf.pages[0].extract_text()
        return ""
    except Exception:
        return ""


def extract_text_from_xlsx(path: Path, selected_sheets: list[str] | None = None) -> str:
    try:
        extractor = ExcelTextExtractor()
        sheets = extractor.extract(path)
        if not sheets:
            return ""
        return flatten_excel_sheets(sheets, selected_sheets)
    except Exception as e:
        logger.error(f"Ошибка чтения Excel {path}: {e}")
        return ""


def safe_json_loads(json_str: str, default_value=None):
    if default_value is None:
        default_value = {}
    if not json_str:
        return default_value
    try:
        return json.loads(json_str)
    except json.JSONDecodeError as e:
        logger.warning(f"JSON Decode Error: {e}. Пробую извлечь первый завершенный JSON.")

        stripped = json_str.strip()
        decoder = json.JSONDecoder()

        try:
            parsed, end = decoder.raw_decode(stripped)
            tail = stripped[end:].strip()
            if tail:
                logger.warning(f"После JSON обнаружен хвост длиной {len(tail)} символов. Использую первый объект.")
            return parsed
        except json.JSONDecodeError:
            extracted = JsonFinder.extract_first_json(stripped)
            if extracted:
                try:
                    return json.loads(extracted)
                except json.JSONDecodeError as nested_exc:
                    logger.error(f"Повторный JSON Decode Error после извлечения: {nested_exc}")
            else:
                logger.error("Не удалось извлечь завершенный JSON из строки.")
            return default_value


def save_debug_text(out_dir: Path, filename: str, content: str) -> None:
    if not content:
        return
    try:
        (out_dir / filename).write_text(content, encoding="utf-8")
    except Exception as exc:
        logger.warning(f"Не удалось сохранить диагностический файл {filename}: {exc}")


def warn_invalid_json(
    out_dir: Path,
    *,
    step_name: str,
    filename: str,
    raw_text: str,
    error_text: str,
    issues: list[str],
) -> None:
    message = f"{step_name}: JSON невалиден, этап продолжен. {error_text}"
    logger.warning(message)
    issues.append(message)
    save_debug_text(out_dir, filename, raw_text)


def ensure_pipeline_json_shape(data: object, fallback_project_name: str = "") -> dict:
    payload = data if isinstance(data, dict) else {}
    project = payload.get("project") if isinstance(payload.get("project"), dict) else {}
    equipment = payload.get("equipment") if isinstance(payload.get("equipment"), list) else []
    tables = payload.get("tables") if isinstance(payload.get("tables"), dict) else {}
    summaries = payload.get("summaries") if isinstance(payload.get("summaries"), dict) else {}

    if fallback_project_name and not project.get("project_code"):
        project["project_code"] = fallback_project_name

    tables.setdefault("equipment_3_1", [])
    tables.setdefault("calc_4_1", [])
    tables.setdefault("ferp_4_2", [])
    tables.setdefault("cable_sections", [])
    tables.setdefault("cable_journal", [])

    cable_totals = summaries.get("cable_sections_totals")
    if not isinstance(cable_totals, dict):
        cable_totals = {}
    for key in ["scs_lines", "insulation_sections", "link_lines", "video_coax_lines", "optical_lines"]:
        cable_totals.setdefault(key, 0)
    summaries["cable_sections_totals"] = cable_totals
    summaries["notes"] = str(summaries.get("notes") or "")

    payload["project"] = project
    payload["equipment"] = equipment
    payload["tables"] = tables
    payload["summaries"] = summaries
    return payload


def strip_cable_artifacts(data: object) -> dict:
    payload = data if isinstance(data, dict) else {}
    tables = payload.get("tables")
    if isinstance(tables, dict):
        tables.pop("cable_sections", None)
        tables.pop("cable_journal", None)
    summaries = payload.get("summaries")
    if isinstance(summaries, dict):
        summaries.pop("cable_sections_totals", None)
    return payload


def validated_has_required_calc_rows(data: object) -> bool:
    if not isinstance(data, dict):
        return False
    tables = data.get("tables")
    if not isinstance(tables, dict):
        return False
    calc_rows = tables.get("calc_4_1")
    return isinstance(calc_rows, list) and len(calc_rows) > 0


def append_journal_entry(settings: PipelineSettings, entry: dict) -> None:
    journal_dir = settings.output_base / JOURNAL_DIR_NAME
    journal_dir.mkdir(parents=True, exist_ok=True)

    csv_path = journal_dir / JOURNAL_CSV_NAME
    jsonl_path = journal_dir / JOURNAL_JSONL_NAME
    logger.info(f"Запись дневника: csv={csv_path}, jsonl={jsonl_path}")
    fieldnames = [
        "timestamp",
        "project",
        "source_file",
        "status",
        "action",
        "llm_provider",
        "equipment_model",
        "cables_model",
        "main_model",
        "output_dir",
        "issues",
    ]
    row = {key: entry.get(key, "") for key in fieldnames}
    row["issues"] = " | ".join(entry.get("issues", []))

    try:
        csv_exists = csv_path.exists()
        with csv_path.open("a", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            if not csv_exists:
                writer.writeheader()
            writer.writerow(row)
    except Exception as exc:
        logger.warning(f"Не удалось записать CSV-дневник: {exc}")

    try:
        with jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as exc:
        logger.warning(f"Не удалось записать JSONL-дневник: {exc}")

    webhook_url = os.getenv(JOURNAL_WEBHOOK_ENV, "").strip()
    if not webhook_url:
        return

    try:
        request = urllib_request.Request(
            webhook_url,
            data=json.dumps(entry, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json; charset=utf-8"},
            method="POST",
        )
        with urllib_request.urlopen(request, timeout=10) as response:
            response.read()
    except (urllib_error.URLError, TimeoutError, OSError) as exc:
        logger.warning(f"Онлайн-дневник недоступен, локальная запись сохранена: {exc}")


def save_report_payload(settings: PipelineSettings, project_name: str, payload: dict[str, str | int]) -> Path:
    journal_dir = settings.output_base / JOURNAL_DIR_NAME
    journal_dir.mkdir(parents=True, exist_ok=True)
    safe_project_name = project_name.replace(" ", "_")
    payload_path = journal_dir / f"report_entry_{safe_project_name}.json"
    payload_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload_path


def format_seconds_brief(seconds: float) -> str:
    total_seconds = max(0, int(round(seconds)))
    minutes, secs = divmod(total_seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}ч {minutes:02d}м {secs:02d}с"
    if minutes:
        return f"{minutes}м {secs:02d}с"
    return f"{secs}с"


def visible_sleep(seconds: float, label: str) -> None:
    remaining = max(0, int(round(seconds)))
    if remaining <= 0:
        return

    logger.info(f"{label}: старт ожидания {format_seconds_brief(remaining)}")
    checkpoints = {remaining}
    checkpoints.update({60, 30, 10, 5, 4, 3, 2, 1})

    while remaining > 0:
        if remaining in checkpoints:
            logger.info(f"{label}: осталось {format_seconds_brief(remaining)}")
        step = 1 if remaining <= 10 else min(30, remaining)
        time.sleep(step)
        remaining -= step

    logger.info(f"{label}: ожидание завершено")


def get_timezone_or_fallback(tz_name: str):
    try:
        return ZoneInfo(tz_name)
    except Exception:
        logger.warning(f"Не удалось загрузить таймзону {tz_name}, использую UTC+09:00.")
        return timezone(timedelta(hours=9))


def get_seconds_until_next_scheduled_start(tz_name: str, hour: int, minute: int) -> tuple[float, datetime, datetime]:
    tz = get_timezone_or_fallback(tz_name)
    now_local = datetime.now(tz)
    target_local = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target_local <= now_local:
        target_local += timedelta(days=1)
    return (target_local - now_local).total_seconds(), now_local, target_local


def parse_page_range(page_input: str) -> list[int]:
    pages: list[int] = []
    for chunk in page_input.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            start_p, end_p = map(int, chunk.split("-", 1))
            if end_p < start_p:
                raise ValueError(f"Некорректный диапазон страниц: {chunk}")
            pages.extend(range(start_p - 1, end_p))
        else:
            pages.append(int(chunk) - 1)
    return sorted(set(p for p in pages if p >= 0))


def parse_sheet_selector(sheet_input: str) -> list[str]:
    return [chunk.strip() for chunk in sheet_input.split(",") if chunk.strip()]


def prompt_text(label: str, default: str = "") -> str:
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value or default


def prompt_choice(label: str, choices: dict[str, str], default: str) -> str:
    print("\n" + "=" * 60)
    print(label)
    for key, title in choices.items():
        print(f"{key}. {title}")
    print("=" * 60)
    raw = input(f"Ваш выбор [{default}]: ").strip() or default
    return raw


def resolve_action(raw_value: str) -> str:
    aliases = {
        "1": "full",
        "2": "render",
        "3": "skip",
        "4": "rebuild",
        "5": "reask_cables",
        "full": "full",
        "render": "render",
        "skip": "skip",
        "rebuild": "rebuild",
        "reask_cables": "reask_cables",
    }
    return aliases.get(raw_value.strip().lower(), "full")


def flatten_excel_sheets(sheets: dict[str, list[str]], selected_sheets: list[str] | None = None) -> str:
    normalized_selection = {name.casefold(): name for name in selected_sheets or []}
    chunks: list[str] = []
    for sheet_name, lines in sheets.items():
        if normalized_selection and sheet_name.casefold() not in normalized_selection:
            continue
        chunks.append(f"=== Лист: {sheet_name} ===")
        chunks.extend(lines)
        chunks.append("")
    return "\n".join(chunks).strip()


def split_excel_sections(sheets: dict[str, list[str]]) -> tuple[str, str, str]:
    spec_markers = ("специф", "ведомость", "equipment", "material", "materials")
    cable_markers = ("кабель", "cable", "соединен", "connections")
    spec_sheet_names: list[str] = []
    cable_sheet_names: list[str] = []

    for sheet_name, lines in sheets.items():
        haystack = f"{sheet_name}\n" + "\n".join(lines[:80])
        haystack_lower = haystack.lower()
        if any(marker in haystack_lower for marker in spec_markers):
            spec_sheet_names.append(sheet_name)
        if any(marker in haystack_lower for marker in cable_markers):
            cable_sheet_names.append(sheet_name)

    full_text = flatten_excel_sheets(sheets)
    spec_text = flatten_excel_sheets(sheets, spec_sheet_names) if spec_sheet_names else ""
    cable_text = flatten_excel_sheets(sheets, cable_sheet_names) if cable_sheet_names else ""
    return full_text, spec_text, cable_text


def get_first_excel_text(sheets: dict[str, list[str]]) -> str:
    for sheet_name, lines in sheets.items():
        return f"=== Лист: {sheet_name} ===\n" + "\n".join(lines[:100])
    return ""


def extract_smart_sections(pdf_path: Path):
    """
    Умный поиск с поддержкой 'битой' кодировки (Mojibake).
    Если не находит текст напрямую, пробует перекодировать cp1252 -> cp1251.
    """
    try:
        import pdfplumber

        # Функция для лечения кракозябр (Êîðïóñ -> Корпус)
        def fix_mojibake(text):
            if not text: return ""
            try:
                # Пытаемся представить, что это Win-1252 и вернуть в Win-1251
                return text.encode('cp1252').decode('cp1251')
            except:
                return text

        # --- ЭТАП 1: СКАНИРОВАНИЕ ---
        pages_data = []  # Храним: { 'raw': текст, 'fixed': леченый_текст, 'is_broken': флаг }

        with pdfplumber.open(pdf_path) as pdf:
            total_pages = len(pdf.pages)
            for page in pdf.pages:
                raw_text = (page.extract_text() or "")
                # Пробуем починить сразу
                fixed_text = fix_mojibake(raw_text)

                # Простая эвристика: если в "леченом" тексте больше русских букв, чем в исходном - значит кодировка была битая
                ru_chars_raw = sum(1 for c in raw_text if 'а' <= c.lower() <= 'я')
                ru_chars_fixed = sum(1 for c in fixed_text if 'а' <= c.lower() <= 'я')

                is_broken = ru_chars_fixed > ru_chars_raw and ru_chars_fixed > 10

                # Для поиска используем тот вариант, где больше русских букв, или тот, что чище
                search_text = fixed_text.lower() if is_broken else raw_text.lower()
                # Убираем переносы для поиска фраз
                search_text_flat = search_text.replace('\n', ' ')

                pages_data.append({
                    "text_flat": search_text_flat,  # Для поиска
                    "is_broken": is_broken  # Маркер для извлечения
                })

        logger.info(f"Всего страниц: {total_pages}")

        # Логируем, если нашли битые страницы
        broken_count = sum(1 for p in pages_data if p['is_broken'])
        if broken_count > 0:
            logger.warning(f"Обнаружено {broken_count} страниц с битой кодировкой. Будет применено автоисправление.")

        # --- НАСТРОЙКИ ПОИСКА ---
        cable_keywords = ["кабельный журнал", "cable schedule"]
        # Добавляем "perechen" и прочее на случай совсем плохой кодировки, но fix_mojibake должен спасти
        spec_keywords = ["пецификация", "specifications"]

        strict_spec_headers = [
            "поставщик", "код продук", "код оборуд", "завод", "масса", "тип, марка",
            "обозначение", "кол."  # Добавил более простые, так как в битых файлах часто все сложно
        ]

        forbidden_for_spec = ["эскизная схема", "схема размещения"]

        def find_start_index(pages_data, keywords, is_spec=False):
            offset = 3 if len(pages_data) > 10 else 0

            for kw in keywords:
                for i in range(offset, len(pages_data)):
                    text = pages_data[i]["text_flat"]

                    if kw in text:
                        if is_spec:
                            # Проверка на стоп-слова
                            found_stop = [stop for stop in forbidden_for_spec if stop in text]
                            if found_stop:
                                logger.warning(
                                    f"Стр {i + 1}: Найдено '{kw}', но есть стоп-слово '{found_stop[0]}'. Пропуск.")
                                continue

                            # Проверка колонок (смягченная для битых файлов)
                            hits = [h for h in strict_spec_headers if h in text]
                            # Если нашли 2+ совпадения заголовков ИЛИ 1 совпадение специфичного (Поставщик)
                            strong_hit = any(x in hits for x in ["поставщик", "код продук", "масса"])

                            if len(hits) < 2 and not strong_hit:
                                logger.warning(f"Стр {i + 1}: Найдено '{kw}', но мало колонок {hits}. Пропуск.")
                                continue

                            logger.success(f"Стр {i + 1}: Найдено '{kw}' + колонки {hits}. БЕРЕМ!")

                        return i
            return -1

        # Ищем
        logger.info("--- Поиск Спецификации ---")
        spec_idx = find_start_index(pages_data, spec_keywords, is_spec=True)

        logger.info("--- Поиск Кабельного ---")
        cable_idx = find_start_index(pages_data, cable_keywords, is_spec=False)

        # Fallback: Если Спецификация не найдена строгим поиском, но найден Кабельный,
        # часто Спецификация идет сразу после Кабельного или перед ним.
        # В твоем случае (Кабельный=12, Спецификация=?)

        # --- ЭТАП 2: РАСЧЕТ ДИАПАЗОНОВ ---
        spec_range = []
        cable_range = []

        if spec_idx != -1 and cable_idx != -1:
            if spec_idx < cable_idx:
                spec_range = range(spec_idx, cable_idx)
                cable_range = range(cable_idx, total_pages)
            else:
                cable_range = range(cable_idx, spec_idx)
                spec_range = range(spec_idx, total_pages)

        elif spec_idx != -1:
            spec_range = range(spec_idx, total_pages)

        elif cable_idx != -1:
            # СЛУЧАЙ ИЗ ЛОГА: Нашли Кабельный (12), но не нашли Спецификацию
            cable_range = range(cable_idx, total_pages)
            logger.warning("Спецификация не найдена по маркерам. Ищем 'дырку' в страницах.")

            # Если кабельный начался на 12 стр, а всего 19.
            # Возможно, Спецификация была ДО кабельного? (но мы её пропустили из-за эскизов)
            # Или ПОСЛЕ?

            # Попробуем проанализировать страницы ПОСЛЕ кабельного
            # Если Кабельный (12) идет до конца, то спецификация могла быть "внутри" или в конце.
            # Но давай пока оставим как есть: кабельный забрал все.
            pass

        # Вывод плана
        s_list = [i + 1 for i in spec_range]
        c_list = [i + 1 for i in cable_range]
        logger.info(f"📋 ПЛАН ИЗВЛЕЧЕНИЯ:")
        logger.info(f"   Кабели:       {c_list}")
        logger.info(f"   Спецификация: {s_list}")

        # --- ЭТАП 3: ИЗВЛЕЧЕНИЕ С ЛЕЧЕНИЕМ ---
        full_text = ""
        spec_text = ""
        cable_text = ""

        with pdfplumber.open(pdf_path) as pdf:
            # Full Text
            full_chunks = []
            for i, page in enumerate(pdf.pages):
                txt = page.extract_text() or ""
                if pages_data[i]["is_broken"]:
                    txt = fix_mojibake(txt)
                full_chunks.append(txt)
            full_text = "\n".join(full_chunks)

            # Spec Text
            spec_chunks = []
            for i in spec_range:
                txt = pdf.pages[i].extract_text() or ""
                if pages_data[i]["is_broken"]:
                    txt = fix_mojibake(txt)
                spec_chunks.append(txt)
            spec_text = "\n".join(spec_chunks)

            # Cable Text
            cable_chunks = []
            for i in cable_range:
                txt = pdf.pages[i].extract_text() or ""
                if pages_data[i]["is_broken"]:
                    txt = fix_mojibake(txt)
                cable_chunks.append(txt)
            cable_text = "\n".join(cable_chunks)

        return full_text, spec_text, cable_text

    except Exception as e:
        logger.error(f"Ошибка extract_smart_sections: {e}")
        return "", "", ""


def extract_section_text(full_text: str, keywords: list) -> str:
    """Универсальная функция поиска раздела."""
    lower_text = full_text.lower()
    start_idx = -1
    for kw in keywords:
        # Ищем с конца, чтобы не цеплять оглавление
        idx = lower_text.rfind(kw.lower())
        if idx != -1:
            start_idx = idx
            break

    if start_idx != -1:
        logger.info(f"Найден раздел по ключевому слову (индекс {start_idx})")
        return full_text[start_idx:]

    logger.warning(f"Ключевые слова {keywords} не найдены, используем весь текст.")
    return full_text


def get_main_prompt(template_path: Path, first_page_text, equipment_json):
    # Пытаемся загрузить внешний файл, если его нет — заглушка
    try:
        base_prompt = template_path.read_text(encoding="utf-8")

    except FileNotFoundError:
        logger.warning(f"{template_path.name} не найден!")
        base_prompt = "Сформируй JSON на основе данных: {rows}"

    combined_text = f"""
=== ПЕРВАЯ СТРАНИЦА ПРОЕКТА ===
{first_page_text}

=== СПИСОК ОБОРУДОВАНИЯ (ПРЕДВАРИТЕЛЬНЫЙ) ===
{json.dumps(equipment_json, ensure_ascii=False, indent=2)}
"""
    return base_prompt.replace("{rows}", combined_text)


XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
ET.register_namespace("", XLSX_NS)


def _xlsx_tag(local_name: str) -> str:
    return f"{{{XLSX_NS}}}{local_name}"


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _extract_shared_string_items(shared_root: ET.Element | None) -> list[str]:
    if shared_root is None:
        return []
    items: list[str] = []
    for si in shared_root.findall(_xlsx_tag("si")):
        text_parts = [node.text or "" for node in si.iterfind(f".//{_xlsx_tag('t')}")]
        items.append("".join(text_parts))
    return items


def _read_xlsx_cell_value(cell: ET.Element, shared_strings: list[str]) -> str:
    cell_type = cell.get("t")
    if cell_type == "inlineStr":
        text_parts = [node.text or "" for node in cell.iterfind(f".//{_xlsx_tag('t')}")]
        return "".join(text_parts)

    value_node = cell.find(_xlsx_tag("v"))
    if value_node is None or value_node.text is None:
        return ""

    raw_value = value_node.text
    if cell_type == "s":
        index = _safe_int(raw_value, -1)
        if 0 <= index < len(shared_strings):
            return shared_strings[index]
        return ""
    return raw_value


def _make_inline_string_cell(ref: str, value: str) -> ET.Element:
    cell = ET.Element(_xlsx_tag("c"), {"r": ref, "t": "inlineStr"})
    inline = ET.SubElement(cell, _xlsx_tag("is"))
    text_node = ET.SubElement(inline, _xlsx_tag("t"))
    text_node.text = value
    return cell


def _make_number_cell(ref: str, value: int) -> ET.Element:
    cell = ET.Element(_xlsx_tag("c"), {"r": ref})
    value_node = ET.SubElement(cell, _xlsx_tag("v"))
    value_node.text = str(value)
    return cell


def _build_report_row_xml(row_number: int, record: dict[str, str | int]) -> ET.Element:
    row = ET.Element(
        _xlsx_tag("row"),
        {
            "r": str(row_number),
            "spans": "1:5",
            "{http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac}dyDescent": "0.35",
        },
    )
    row.extend(
        [
            _make_inline_string_cell(f"A{row_number}", str(record["filename"])),
            _make_inline_string_cell(f"B{row_number}", str(record["object"])),
            _make_inline_string_cell(f"C{row_number}", str(record["date"])),
            _make_inline_string_cell(f"D{row_number}", str(record["title"])),
            _make_number_cell(f"E{row_number}", int(record["channels"])),
        ]
    )
    return row


def _update_dimension_ref(sheet_root: ET.Element, last_row: int) -> None:
    dimension = sheet_root.find(_xlsx_tag("dimension"))
    if dimension is None:
        dimension = ET.Element(_xlsx_tag("dimension"))
        sheet_root.insert(0, dimension)
    dimension.set("ref", f"A1:E{max(1, last_row)}")


def create_report_workbook(report_path: Path) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)

    workbook_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Sheet1" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>
"""

    workbook_rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>
"""

    root_rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>
"""

    content_types_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>
"""

    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="1">
    <font><sz val="11"/><name val="Calibri"/></font>
  </fonts>
  <fills count="1">
    <fill><patternFill patternType="none"/></fill>
  </fills>
  <borders count="1">
    <border><left/><right/><top/><bottom/><diagonal/></border>
  </borders>
  <cellStyleXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0"/>
  </cellStyleXfs>
  <cellXfs count="1">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
  </cellXfs>
  <cellStyles count="1">
    <cellStyle name="Normal" xfId="0" builtinId="0"/>
  </cellStyles>
</styleSheet>
"""

    app_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">
  <Application>PNR Pipeline</Application>
</Properties>
"""

    now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    core_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:dcmitype="http://purl.org/dc/dcmitype/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:creator>PNR Pipeline</dc:creator>
  <cp:lastModifiedBy>PNR Pipeline</cp:lastModifiedBy>
  <dcterms:created xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:created>
  <dcterms:modified xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:modified>
</cp:coreProperties>
"""

    sheet_root = ET.Element(_xlsx_tag("worksheet"))
    ET.SubElement(sheet_root, _xlsx_tag("dimension"), {"ref": "A1:E1"})
    ET.SubElement(sheet_root, _xlsx_tag("sheetViews"))
    ET.SubElement(sheet_root, _xlsx_tag("sheetFormatPr"), {"defaultRowHeight": "15"})
    sheet_data = ET.SubElement(sheet_root, _xlsx_tag("sheetData"))
    header_row = ET.Element(
        _xlsx_tag("row"),
        {
            "r": "1",
            "spans": "1:5",
            "{http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac}dyDescent": "0.35",
        },
    )
    header_row.extend(
        [
            _make_inline_string_cell("A1", "Имя файла"),
            _make_inline_string_cell("B1", "Объект"),
            _make_inline_string_cell("C1", "Дата"),
            _make_inline_string_cell("D1", "титул"),
            _make_inline_string_cell("E1", "кол-во каналов"),
        ]
    )
    sheet_data.append(header_row)
    sheet_xml = ET.tostring(sheet_root, encoding="utf-8", xml_declaration=True)

    with zipfile.ZipFile(report_path, "w", compression=zipfile.ZIP_DEFLATED) as workbook_zip:
        workbook_zip.writestr("[Content_Types].xml", content_types_xml)
        workbook_zip.writestr("_rels/.rels", root_rels_xml)
        workbook_zip.writestr("docProps/app.xml", app_xml)
        workbook_zip.writestr("docProps/core.xml", core_xml)
        workbook_zip.writestr("xl/workbook.xml", workbook_xml)
        workbook_zip.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        workbook_zip.writestr("xl/styles.xml", styles_xml)
        workbook_zip.writestr("xl/worksheets/sheet1.xml", sheet_xml)

    logger.info(f"Создан новый report.xlsx: {report_path}")


def build_report_entry_payload(source_filename: str, validated_data: dict) -> dict[str, str | int]:
    project = validated_data.get("project") or {}
    tables = validated_data.get("tables") or {}
    calc_rows = tables.get("calc_4_1") or []
    channels_count = sum(_safe_int(row.get("ki")) + _safe_int(row.get("ku")) for row in calc_rows)

    return {
        "filename": source_filename,
        "object": str(project.get("site_title") or "").strip(),
        "date": datetime.now().strftime("%d.%m.%Y"),
        "title": str(project.get("project_title") or "").strip(),
        "channels": channels_count,
    }


def append_report_entry(report_path: Path, record: dict[str, str | int]) -> None:
    if not report_path.exists():
        create_report_workbook(report_path)

    with zipfile.ZipFile(report_path, "r") as source_zip:
        workbook_parts = {name: source_zip.read(name) for name in source_zip.namelist()}

    sheet_root = ET.fromstring(workbook_parts["xl/worksheets/sheet1.xml"])
    shared_root = None
    if "xl/sharedStrings.xml" in workbook_parts:
        shared_root = ET.fromstring(workbook_parts["xl/sharedStrings.xml"])
    shared_strings = _extract_shared_string_items(shared_root)

    sheet_data = sheet_root.find(_xlsx_tag("sheetData"))
    if sheet_data is None:
        raise RuntimeError("sheetData не найден в report.xlsx")

    target_row: ET.Element | None = None
    max_row = 1
    for row in sheet_data.findall(_xlsx_tag("row")):
        row_number = _safe_int(row.get("r"), 0)
        max_row = max(max_row, row_number)
        for cell in row.findall(_xlsx_tag("c")):
            if cell.get("r") == f"A{row_number}" and _read_xlsx_cell_value(cell, shared_strings) == str(record["filename"]):
                target_row = row
                break
        if target_row is not None:
            break

    if target_row is None:
        row_number = max_row + 1
        target_row = _build_report_row_xml(row_number, record)
        sheet_data.append(target_row)
    else:
        row_number = _safe_int(target_row.get("r"), max_row + 1)
        replacement_row = _build_report_row_xml(row_number, record)
        row_index = list(sheet_data).index(target_row)
        sheet_data.remove(target_row)
        sheet_data.insert(row_index, replacement_row)

    _update_dimension_ref(sheet_root, max(max_row, row_number))
    workbook_parts["xl/worksheets/sheet1.xml"] = ET.tostring(sheet_root, encoding="utf-8", xml_declaration=True)

    temp_report = report_path.with_name(
        f"{report_path.stem}.{int(time.time() * 1000)}.tmp{report_path.suffix}"
    )
    with zipfile.ZipFile(temp_report, "w", compression=zipfile.ZIP_DEFLATED) as target_zip:
        for name, content in workbook_parts.items():
            target_zip.writestr(name, content)
    temp_report.replace(report_path)
    logger.info(f"report.xlsx обновлен: {report_path}")


def fix_ferp_structure(data: dict) -> dict:
    equipment = data.get("equipment", [])
    if not equipment:
        return data

    fixed_count = 0
    for item in equipment:
        ferp_list = item.get("ferp")
        if not ferp_list:
            continue

        new_ferp_list = []
        for entry in ferp_list:
            if isinstance(entry, str):
                parts = entry.split(" - ", 1)
                code = parts[0].strip()
                title = parts[1].strip() if len(parts) > 1 else "ПНР оборудования"
                new_ferp_list.append({"code": code, "title": title})
                fixed_count += 1
            elif isinstance(entry, dict):
                new_ferp_list.append(entry)

        item["ferp"] = new_ferp_list

    if fixed_count > 0:
        logger.info(f"Исправлено {fixed_count} записей FERP.")
    return data


def build_project_header_from_json(data: dict, fallback_name: str) -> str:
    project = data.get("project") if isinstance(data, dict) else {}
    if not isinstance(project, dict):
        project = {}

    project_code = str(project.get("project_code") or fallback_name).strip()
    project_title = str(project.get("project_title") or "").strip()
    site_title = str(project.get("site_title") or "").strip()
    category = str(project.get("category") or "").strip()

    header_lines = [
        f"Код проекта: {project_code}",
        f"Название проекта: {project_title or 'Не указано'}",
        f"Объект: {site_title or 'Не указано'}",
    ]
    if category:
        header_lines.append(f"Категория: {category}")
    return "\n".join(header_lines)


def load_cached_pipeline_json(
    path: Path,
    *,
    fallback_project_name: str,
    issues: list[str],
    label: str,
) -> dict | None:
    if not path.exists():
        return None
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        issues.append(f"{label} cache: {e}")
        logger.error(f"Поврежден кэш {path.name}: {e}")
        return None
    return ensure_pipeline_json_shape(cached, fallback_project_name=fallback_project_name)


def recover_cable_json_from_invalid_debug(
    out_dir: Path,
    *,
    fallback_project_name: str,
    issues: list[str],
) -> dict | None:
    debug_path = out_dir / "cables_invalid.json.txt"
    if not debug_path.exists():
        return None

    try:
        raw_text = debug_path.read_text(encoding="utf-8")
    except Exception as exc:
        issues.append(f"cables invalid debug read: {exc}")
        logger.error(f"Не удалось прочитать {debug_path.name}: {exc}")
        return None

    extracted_json = JsonFinder.extract_first_json(raw_text)
    if not extracted_json:
        logger.warning(f"{debug_path.name} найден, но завершенный JSON извлечь не удалось.")
        return None

    recovered = safe_json_loads(extracted_json, default_value=build_empty_cable_payload())
    recovered = ensure_pipeline_json_shape(recovered, fallback_project_name=fallback_project_name)
    logger.warning(f"Восстановлен cable JSON из {debug_path.name}. Повторный LLM-запрос пропущен.")
    issues.append("cables: восстановлено из cables_invalid.json.txt без повторного LLM-запроса.")
    return recovered


def load_source_sections(file_path: Path) -> tuple[str, str, str, str]:
    suffix = file_path.suffix.lower()

    if suffix == ".pdf":
        full_text, spec_text, cable_text = extract_smart_sections(file_path)
        if full_text and not spec_text.strip():
            spec_text = extract_section_text(
                full_text,
                ["спецификация", "пецификация", "specification", "specifications"],
            )
        if full_text and not cable_text.strip():
            cable_text = extract_section_text(
                full_text,
                ["кабельный журнал", "кабельный", "cable schedule", "cable journal"],
            )
            if cable_text.strip() == full_text.strip():
                logger.warning(
                    f"{file_path.name}: авто-поиск кабельного раздела не дал отдельный диапазон. "
                    "Для этапа кабелей будет использован полный PDF-текст."
                )
        first_page = get_first_page_text(file_path)
        return full_text, spec_text, cable_text, first_page

    if suffix == ".xlsx":
        extractor = ExcelTextExtractor()
        sheets = extractor.extract(file_path)
        full_text, spec_text, cable_text = split_excel_sections(sheets)
        first_page = get_first_excel_text(sheets)
        return full_text, spec_text, cable_text, first_page

    if suffix == ".json":
        raw_json = file_path.read_text(encoding="utf-8")
        parsed_json = safe_json_loads(raw_json, default_value={})
        first_page = build_project_header_from_json(parsed_json, file_path.stem)
        return raw_json, raw_json, "", first_page

    raise ValueError(f"Неподдерживаемый формат файла: {file_path.suffix}")


# --- ОСНОВНАЯ ЛОГИКА ---

def move_file_to(source_path: Path, destination_dir: Path):
    destination_dir.mkdir(parents=True, exist_ok=True)
    try:
        shutil.move(str(source_path), str(destination_dir / source_path.name))
    except Exception as e:
        logger.error(f"Не удалось переместить файл {source_path.name}: {e}")


def resolve_openrouter_model(cfg: Config, model_name: str) -> str:
    return cfg.openrouter_models.get(model_name, model_name)


def create_llm_client(cfg: Config, provider: str, model_name: str):
    provider_norm = (provider or "").strip().lower()

    if provider_norm == "gemini":
        if not cfg.gemini_api_keys:
            raise ValueError("Выбран Gemini, но gemini_api_keys пуст.")
        return GeminiLLM(model_name, cfg.gemini_api_keys)

    if provider_norm == "openrouter":
        if not cfg.openrouter_api_key:
            raise ValueError("Выбран OpenRouter, но openrouter_api_key пуст.")
        real_model = resolve_openrouter_model(cfg, model_name)
        return OpenRouterLLM(real_model, cfg.openrouter_api_key, cfg.openrouter_base_url)

    if provider_norm == "ollama":
        return OllamaLLM(cfg.ollama_host, model_name, cfg.ollama_token)

    raise ValueError(f"Неподдерживаемый провайдер LLM: {provider}")


class LLMRateLimiter:
    def __init__(self, min_interval_sec: float):
        self.min_interval_sec = max(0.0, float(min_interval_sec))
        self._next_allowed_at = 0.0

    def wait(self):
        if self.min_interval_sec <= 0:
            return
        now = time.monotonic()
        sleep_for = self._next_allowed_at - now
        if sleep_for > 0:
            visible_sleep(sleep_for, "Rate limiter до следующего LLM-запроса")
        self._next_allowed_at = time.monotonic() + self.min_interval_sec


def is_retryable_llm_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    markers = (
        "429", "quota", "rate limit", "resource exhausted", "temporar", "timeout",
        "503", "502", "504", "connection reset", "overloaded", "high demand",
    )
    return any(marker in msg for marker in markers)


def unique_models(primary: str, fallbacks: tuple[str, ...]) -> list[str]:
    ordered: list[str] = []
    for model in (primary, *fallbacks):
        cleaned = (model or "").strip()
        if cleaned and cleaned not in ordered:
            ordered.append(cleaned)
    return ordered


def is_gemini_model_name(model_name: str) -> bool:
    return (model_name or "").strip().lower().startswith("gemini")


def build_provider_model_plan(
    cfg: Config,
    provider: str,
    primary_model: str,
    fallback_models: tuple[str, ...],
) -> list[tuple[str, list[str]]]:
    models_chain = unique_models(primary_model, fallback_models)
    if not models_chain:
        return []

    provider_norm = (provider or "").strip().lower()
    if provider_norm != "gemini":
        return [(provider_norm, models_chain)]

    gemini_models = [model for model in models_chain if is_gemini_model_name(model)]
    openrouter_models = [model for model in models_chain if not is_gemini_model_name(model)]
    plan: list[tuple[str, list[str]]] = []

    if gemini_models:
        plan.append(("gemini", gemini_models))

    if cfg.openrouter_api_key:
        if not openrouter_models:
            openrouter_models = [cfg.openrouter_models.get("best", "openrouter/elephant-alpha")]
        plan.append(("openrouter", openrouter_models))

    if not plan:
        plan.append(("gemini", models_chain))

    return plan


def generate_with_policy(
    cfg: Config,
    options: RunOptions,
    limiter: LLMRateLimiter,
    step_name: str,
    prompt: str,
    primary_model: str,
    fallback_models: tuple[str, ...],
) -> str:
    provider_plan = build_provider_model_plan(
        cfg=cfg,
        provider=options.llm_provider,
        primary_model=primary_model,
        fallback_models=fallback_models,
    )
    if not provider_plan:
        raise ValueError(f"{step_name}: не задана модель.")

    last_error: Exception | None = None
    retries = max(1, int(options.llm_max_retries_per_model))
    backoff_base = max(0.0, float(options.llm_backoff_sec))
    backoff_mult = max(1.0, float(options.llm_backoff_multiplier))

    for provider_index, (provider, models_chain) in enumerate(provider_plan, start=1):
        logger.info(
            f"[{step_name}] Цепочка провайдера {provider_index}/{len(provider_plan)}: "
            f"{provider} -> {', '.join(models_chain)}"
        )
        for model in models_chain:
            for attempt in range(1, retries + 1):
                try:
                    limiter.wait()
                    llm = create_llm_client(cfg, provider, model)
                    logger.info(f"[{step_name}] provider={provider}, model={model}, attempt={attempt}/{retries}")
                    response = llm.generate(prompt)
                    if not response or not response.strip():
                        raise RuntimeError(f"[{step_name}] пустой ответ модели")
                    logger.success(
                        f"[{step_name}] Ответ получен: provider={provider}, model={model}, chars={len(response)}"
                    )
                    return response
                except Exception as exc:
                    last_error = exc
                    retryable = is_retryable_llm_error(exc) or "пустой ответ" in str(exc).lower()
                    if not retryable:
                        logger.error(
                            f"[{step_name}] Невосстановимая ошибка на provider={provider}, model={model}: {exc}"
                        )
                        break
                    if attempt >= retries:
                        logger.warning(
                            f"[{step_name}] Лимит ретраев исчерпан для provider={provider}, model={model}: {exc}"
                        )
                        break
                    sleep_s = backoff_base * (backoff_mult ** (attempt - 1)) + random.uniform(0, 0.6)
                    logger.warning(
                        f"[{step_name}] Ошибка на provider={provider}, model={model}: {exc}. "
                        f"Повтор через {sleep_s:.2f}s"
                    )
                    visible_sleep(sleep_s, f"[{step_name}] Пауза перед повторной попыткой")
            logger.warning(
                f"[{step_name}] Переключение на fallback-модель после неуспеха: "
                f"provider={provider}, model={model}"
            )
        if provider_index < len(provider_plan):
            next_provider = provider_plan[provider_index][0]
            logger.warning(
                f"[{step_name}] Ответ от {provider} не получен. Переключаюсь на {next_provider}."
            )

    raise RuntimeError(f"[{step_name}] Все модели не дали валидный ответ. Последняя ошибка: {last_error}")


def process_source_file(source_path: Path, settings: PipelineSettings, options: RunOptions, limiter: LLMRateLimiter):
    logger.info(f"--- Обработка {source_path.name} ---")

    project_name = source_path.stem.replace(" ", "_")
    out_dir = settings.output_base / project_name
    out_dir.mkdir(parents=True, exist_ok=True)
    issues: list[str] = []
    status = "success"
    selected_action = options.action
    journal_started_at = datetime.now().isoformat(timespec="seconds")
    equipment_json_path = out_dir / "equipment_raw.json"
    cables_json_path = out_dir / "cables_parsed.json"
    validated_path = out_dir / "validated.json"

    try:
        action = options.action
        if options.interactive:
            choice = prompt_choice(
                f"ФАЙЛ: {source_path.name}\nВыберите действие:",
                {
                    "1": "Полный цикл (LLM запросы + рендер)",
                    "2": "Только рендер (из существующих JSON)",
                    "3": "Пропустить",
                    "4": "Пересобрать без LLM (из существующих JSON)",
                    "5": "Ещё раз спросить только кабельный журнал",
                },
                default=(
                    "1" if action == "full"
                    else "2" if action == "render"
                    else "3" if action == "skip"
                    else "4" if action == "rebuild"
                    else "5" if action == "reask_cables"
                    else "1"
                ),
            )
            action = resolve_action(choice)
        selected_action = action
        rebuild_no_llm = options.rebuild_no_llm or action == "rebuild"
        reask_cables = options.reask_cables or action == "reask_cables"
        force_cables_regen = options.force_cables_regen

        if action == "render":
            cached_render_validated = load_cached_pipeline_json(
                validated_path,
                fallback_project_name=project_name,
                issues=issues,
                label="validated",
            )
            if cached_render_validated is None or not validated_has_required_calc_rows(cached_render_validated):
                status = "render_error"
                issues.append("validated: calc_4_1 пуста или отсутствует, render выполнен не может быть.")
                logger.error("validated.json поврежден или calc_4_1 пуста. В режиме render LLM-прогон не запускается.")
                return

        if action == "skip":
            status = "skipped"
            logger.info(f"Пропуск файла {source_path.name}")
            return

        if action == "render":
            logger.info(f"Запуск ТОЛЬКО РЕНДЕРА для {source_path.name}")
            try:
                render_pnr_for_object(out_dir, fast_mode=True)
                logger.success(f"Готово: {project_name}")
                if settings.move_source_files:
                    move_file_to(source_path, settings.processed_dir)
            except Exception as e:
                status = "render_error"
                issues.append(f"render: {e}")
                logger.exception(f"Ошибка рендера: {e}")
            return

        cfg = Config.load()
        llm_provider = (options.llm_provider or "").strip().lower()
        need_any_llm = not rebuild_no_llm or reask_cables
        need_provider_for_cables = reask_cables or not rebuild_no_llm
        if need_any_llm and llm_provider == "gemini" and not cfg.gemini_api_keys:
            status = "config_error"
            issues.append("Gemini API ключи не найдены.")
            logger.error("Gemini API ключи не найдены.")
            return
        if need_any_llm and llm_provider == "openrouter" and not cfg.openrouter_api_key:
            status = "config_error"
            issues.append("OpenRouter API ключ не найден.")
            logger.error("OpenRouter API ключ не найден.")
            return
        logger.info(
            f"LLM provider={llm_provider}, equipment={options.model_equipment}, "
            f"cables={options.model_cables}, main={options.model_main}"
        )
        if rebuild_no_llm:
            logger.info("Режим rebuild_no_llm: equipment/main не будут обращаться к LLM.")
        if reask_cables:
            logger.info("Режим reask_cables: кабельный журнал будет запрошен заново, equipment будет взят из кэша при наличии.")

        logger.info(f"Чтение исходного файла ({source_path.suffix.lower()}) и разделение на секции...")
        full_text, spec_text, auto_cable_text, source_header_text = load_source_sections(source_path)

        if not full_text:
            status = "input_error"
            issues.append(f"Не удалось извлечь текст из {source_path.suffix.lower()}")
            logger.error(f"Не удалось извлечь текст из {source_path.suffix.lower()}")
            return

        (out_dir / "full_text.txt").write_text(full_text, encoding="utf-8")
        (out_dir / "debug_spec_text.txt").write_text(spec_text, encoding="utf-8")

        logger.info("Шаг 1: Анализ оборудования (Спецификация)...")

        source_suffix = source_path.suffix.lower()
        is_excel = source_suffix == ".xlsx"
        is_json = source_suffix == ".json"
        final_spec_text = spec_text
        equipment_data: dict | None = None
        spec_pages_input = options.spec_pages
        spec_sheets_input = options.spec_sheets

        cached_equipment_data = load_cached_pipeline_json(
            equipment_json_path,
            fallback_project_name=project_name,
            issues=issues,
            label="equipment",
        )
        cached_validated_data = load_cached_pipeline_json(
            validated_path,
            fallback_project_name=project_name,
            issues=issues,
            label="validated",
        )
        if cached_validated_data is not None and not validated_has_required_calc_rows(cached_validated_data):
            logger.warning("validated.json найден, но таблица calc_4_1 пуста или отсутствует. Кэш считается невалидным.")
            issues.append("validated: calc_4_1 пуста или отсутствует, существующий validated.json проигнорирован.")
            cached_validated_data = None
            cached_equipment_data = None
            rebuild_no_llm = False
            reask_cables = False
            force_cables_regen = True

        if is_json:
            logger.info("Источник JSON: этап выделения оборудования через LLM пропускается.")
            source_payload = safe_json_loads(full_text, default_value={})
            if not source_payload:
                warn_invalid_json(
                    out_dir,
                    step_name="source_input",
                    filename="source_input_invalid.json.txt",
                    raw_text=full_text,
                    error_text="Не удалось распарсить входной JSON, использую пустую структуру.",
                    issues=issues,
                )
            equipment_data = ensure_pipeline_json_shape(source_payload, fallback_project_name=project_name)
            (out_dir / "source_input.json").write_text(
                json.dumps(equipment_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        elif reask_cables and cached_equipment_data is not None:
            logger.info("Режим reask_cables: используем существующий equipment_raw.json без запроса к LLM.")
            equipment_data = cached_equipment_data
        elif rebuild_no_llm and cached_equipment_data is not None:
            logger.info("Режим rebuild_no_llm: используем существующий equipment_raw.json.")
            equipment_data = cached_equipment_data
        elif not spec_text.strip():
            logger.warning("Автоматический текст спецификации пуст!")
            issues.append("spec: автоматический текст спецификации пуст.")
            if options.interactive and not (spec_pages_input or spec_sheets_input):
                print("\n" + "=" * 60)
                print("Спецификация не найдена автоматически.")
                if is_excel:
                    spec_sheets_input = prompt_text(
                        "Укажите листы для Спецификации (например, Лист1,Спецификация) или Enter для пропуска)"
                    )
                else:
                    spec_pages_input = prompt_text(
                        "Укажите страницы для Спецификации (например, 2-5, 2,4,6 или Enter для пропуска)"
                    )
                print("=" * 60 + "\n")

            if is_excel and spec_sheets_input:
                try:
                    selected_sheets = parse_sheet_selector(spec_sheets_input)
                    logger.info(f"Извлечение спецификации с листов: {spec_sheets_input}")
                    final_spec_text = extract_text_from_xlsx(source_path, selected_sheets=selected_sheets)
                    (out_dir / "debug_spec_text_manual.txt").write_text(final_spec_text, encoding="utf-8")
                except Exception as e:
                    issues.append(f"spec manual selection: {e}")
                    logger.error(f"Ошибка ввода листов спецификации: {e}. Пропуск.")
            elif spec_pages_input:
                try:
                    page_range = parse_page_range(spec_pages_input)
                    logger.info(f"Извлечение спецификации со страниц: {spec_pages_input}")
                    final_spec_text = extract_text_from_pdf(source_path, page_range=page_range)
                    (out_dir / "debug_spec_text_manual.txt").write_text(final_spec_text, encoding="utf-8")
                except Exception as e:
                    issues.append(f"spec manual selection: {e}")
                    logger.error(f"Ошибка ввода страниц спецификации: {e}. Пропуск.")

        if not is_json and equipment_data is None:
            if not final_spec_text.strip():
                logger.warning("Спецификация пуста или пропущена. JSON оборудования будет пустым.")
                issues.append("equipment: спецификация пуста, использован пустой список оборудования.")
                equipment_data = ensure_pipeline_json_shape({"equipment": []}, fallback_project_name=project_name)
            elif rebuild_no_llm or reask_cables:
                logger.info("Пропуск LLM-анализа оборудования. Используется пустой/кэшированный JSON оборудования.")
                issues.append("equipment: LLM шаг пропущен, использован пустой список оборудования.")
                equipment_data = ensure_pipeline_json_shape({"equipment": []}, fallback_project_name=project_name)
            else:
                logger.info(
                    "Шаг 1 LLM: отправляю спецификацию через PROMPT_EQUIPMENT на модель оборудования."
                )
                eq_resp = generate_with_policy(
                    cfg=cfg,
                    options=options,
                    limiter=limiter,
                    step_name="equipment",
                    prompt=PROMPT_EQUIPMENT + f"\n\nТЕКСТ СПЕЦИФИКАЦИИ:\n{final_spec_text[:50000]}",
                    primary_model=options.model_equipment,
                    fallback_models=options.model_equipment_fallbacks,
                )
                save_debug_text(out_dir, "equipment_llm_response.txt", eq_resp)
                eq_json_str = JsonFinder.extract_first_json(eq_resp)
                equipment_data = safe_json_loads(eq_json_str, default_value={"equipment": []})
                if eq_json_str and equipment_data == {"equipment": []}:
                    warn_invalid_json(
                        out_dir,
                        step_name="equipment",
                        filename="equipment_invalid.json.txt",
                        raw_text=eq_json_str,
                        error_text="Использован пустой список оборудования.",
                        issues=issues,
                    )
                elif not eq_json_str:
                    issues.append("equipment: JSON не найден в ответе LLM, использован пустой список оборудования.")
                    logger.warning("equipment: JSON не найден в ответе LLM, использован пустой список оборудования.")
                equipment_data = ensure_pipeline_json_shape(equipment_data, fallback_project_name=project_name)
                logger.info(f"equipment: найдено позиций оборудования = {len(equipment_data.get('equipment', []))}")

        equipment_json_path.write_text(
            json.dumps(equipment_data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        logger.info("Шаг 2: Анализ кабельного журнала...")
        if options.skip_cables:
            logger.info(
                "SCRIPT_SKIP_CABLES=True. Поиск и опрос кабельного журнала полностью пропускаются."
            )
            issues.append("cables: этап полностью пропущен по флагу SCRIPT_SKIP_CABLES.")
            if cables_json_path.exists():
                try:
                    cables_json_path.unlink()
                    logger.info("Удален stale cables_parsed.json, так как SCRIPT_SKIP_CABLES=True.")
                except Exception as e:
                    issues.append(f"cables cleanup: {e}")
                    logger.warning(f"Не удалось удалить stale cables_parsed.json: {e}")
            cable_data = {"tables": {}, "summaries": {}}
        else:
            cable_data = None

        if options.skip_cables:
            pass
        elif reask_cables:
            logger.info("Режим reask_cables: существующий cables_parsed.json будет проигнорирован и создан заново.")
            cable_data = None
        elif cables_json_path.exists() and not force_cables_regen:
            logger.info(f"Файл {cables_json_path.name} уже существует. Пропускаем генерацию.")
            try:
                cable_data = json.loads(cables_json_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                issues.append(f"cables existing: {e}")
                logger.error(f"Существующий файл {cables_json_path.name} поврежден. Будет сгенерирован заново.")
                cables_json_path.unlink()
                cable_data = None
        else:
            cable_data = None

        if cable_data is None and not reask_cables:
            recovered_cable_data = recover_cable_json_from_invalid_debug(
                out_dir,
                fallback_project_name=project_name,
                issues=issues,
            )
            if recovered_cable_data is not None:
                cable_data = recovered_cable_data
                cables_json_path.write_text(json.dumps(cable_data, ensure_ascii=False, indent=2), encoding="utf-8")

        if cable_data is None:
            cable_pages_input = options.cable_pages
            cable_sheets_input = options.cable_sheets
            selected_cable_sheets: list[str] | None = None
            if is_json:
                logger.info("Источник JSON не содержит авто-источник кабельного журнала. Будет использован только существующий cables_parsed.json.")
                final_cable_text = ""
            elif options.interactive and not (cable_pages_input or cable_sheets_input):
                print("\n" + "=" * 60)
                print(f"Обработка файла: {source_path.name}")
                print("Будет использован авто-поиск, если страницы не указать вручную.")
                if is_excel:
                    cable_sheets_input = prompt_text(
                        "Укажите листы для Кабельного журнала (например, Кабели,Sheet2) или Enter для авто-поиска)"
                    )
                else:
                    cable_pages_input = prompt_text(
                        "Укажите страницы для Кабельного журнала (например, 12-15, 12,14 или Enter для авто-поиска)"
                    )
                print("=" * 60 + "\n")

            if is_excel and cable_sheets_input:
                try:
                    selected_cable_sheets = parse_sheet_selector(cable_sheets_input)
                except Exception as e:
                    issues.append(f"cables manual selection: {e}")
                    logger.error(f"Ошибка ввода листов: {e}. Используем все листы для детерминированного разбора и авто-поиск для LLM.")
                    selected_cable_sheets = None

            if is_excel:
                try:
                    cable_data = try_build_cable_json_from_excel(
                        source_path,
                        project_code=project_name,
                        selected_sheets=selected_cable_sheets,
                    )
                except Exception as e:
                    issues.append(f"cables structured parser: {e}")
                    logger.error(f"Ошибка детерминированного разбора кабельного Excel: {e}")
                    cable_data = None

                if cable_data is not None:
                    logger.info("Кабельный журнал разобран детерминированным Excel-парсером. LLM-этап пропущен.")
                elif selected_cable_sheets:
                    logger.info(f"Извлечение текста с листов: {cable_sheets_input}")
                    final_cable_text = extract_text_from_xlsx(source_path, selected_sheets=selected_cable_sheets)
                else:
                    logger.info("Детерминированный разбор Excel не сработал. Переходим к текстовому/LLM разбору.")
                    final_cable_text = auto_cable_text
            elif not is_json:
                final_cable_text = ""

            if cable_data is None and is_excel and cable_sheets_input and not final_cable_text:
                try:
                    logger.info(f"Извлечение текста с листов: {cable_sheets_input}")
                    final_cable_text = extract_text_from_xlsx(source_path, selected_sheets=selected_cable_sheets)
                except Exception as e:
                    issues.append(f"cables manual selection: {e}")
                    logger.error(f"Ошибка ввода листов: {e}. Используем авто-поиск.")
                    final_cable_text = auto_cable_text
            elif cable_data is None and cable_pages_input:
                try:
                    page_range = parse_page_range(cable_pages_input)
                    logger.info(f"Извлечение текста со страниц: {cable_pages_input}")
                    final_cable_text = extract_text_from_pdf(source_path, page_range=page_range)
                except Exception as e:
                    issues.append(f"cables manual selection: {e}")
                    logger.error(f"Ошибка ввода страниц: {e}. Используем авто-поиск.")
                    final_cable_text = auto_cable_text
            elif cable_data is None:
                logger.info("Используется автоматический поиск раздела.")
                final_cable_text = auto_cable_text

            if cable_data is None:
                (out_dir / "debug_cable_text_used.txt").write_text(final_cable_text, encoding="utf-8")

            allow_cable_llm = need_provider_for_cables and (not rebuild_no_llm or reask_cables)

            if cable_data is None and not final_cable_text.strip():
                logger.warning("Текст КЖ пуст! Пропускаем этап кабелей.")
                issues.append("cables: текст кабельного журнала пуст, использованы пустые таблицы.")
                cable_data = build_empty_cable_payload()
            elif cable_data is None and not allow_cable_llm:
                logger.info("Режим rebuild_no_llm: LLM-опрос кабельного журнала отключен.")
                issues.append("cables: LLM шаг пропущен, использованы пустые кабельные таблицы.")
                cable_data = build_empty_cable_payload()
            elif cable_data is None:
                logger.info(
                    "Шаг 2 LLM: отправляю кабельный журнал через PROMPT_CABLES на модель кабелей. "
                    f"Минимальная пауза между LLM-запросами: {int(options.llm_min_interval_sec)} сек."
                )
                cable_resp = generate_with_policy(
                    cfg=cfg,
                    options=options,
                    limiter=limiter,
                    step_name="cables",
                    prompt=PROMPT_CABLES + f"\n\nТЕКСТ КАБЕЛЬНОГО ЖУРНАЛА:\n{final_cable_text[:40000]}",
                    primary_model=options.model_cables,
                    fallback_models=options.model_cables_fallbacks,
                )
                cable_json_str = JsonFinder.extract_first_json(cable_resp)
                cable_data = safe_json_loads(
                    cable_json_str,
                    default_value=build_empty_cable_payload(),
                )
                if cable_json_str and cable_data == build_empty_cable_payload():
                    warn_invalid_json(
                        out_dir,
                        step_name="cables",
                        filename="cables_invalid.json.txt",
                        raw_text=cable_json_str,
                        error_text="Использованы пустые кабельные таблицы.",
                        issues=issues,
                    )
                elif not cable_json_str:
                    issues.append("cables: JSON не найден в ответе LLM, использованы пустые кабельные таблицы.")
                    logger.warning("cables: JSON не найден в ответе LLM, использованы пустые кабельные таблицы.")

            cable_data = ensure_pipeline_json_shape(cable_data, fallback_project_name=project_name)
            cables_json_path.write_text(json.dumps(cable_data, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            if not options.skip_cables:
                cable_data = ensure_pipeline_json_shape(cable_data, fallback_project_name=project_name)

        logger.info("Шаг 3: Сборка итогового JSON...")

        main_prompt_text = get_main_prompt(cfg.prompt_file, source_header_text, equipment_data).replace("{schema}", cfg.schema_json)
        save_debug_text(out_dir, "main_prompt_used.txt", main_prompt_text)
        main_default = ensure_pipeline_json_shape(
            {
                "project": equipment_data.get("project", {}),
                "equipment": equipment_data.get("equipment", []),
                "tables": {} if options.skip_cables else cable_data.get("tables", {}),
                "summaries": {} if options.skip_cables else cable_data.get("summaries", {}),
            },
            fallback_project_name=project_name,
        )
        if options.skip_cables:
            main_default = strip_cable_artifacts(main_default)

        if rebuild_no_llm or reask_cables:
            if cached_validated_data is not None:
                logger.info("Шаг main без LLM: используем существующий validated.json как базу для рендера/слияния.")
                main_data = cached_validated_data
            else:
                logger.warning("validated.json не найден. Собираю fallback-структуру из equipment_raw.json и cables_parsed.json.")
                issues.append("main: validated.json не найден, использована fallback-структура без LLM.")
                main_data = main_default
        else:
            logger.info(
                "Шаг 3 LLM: отправляю первую страницу проекта и equipment JSON на старшую модель "
                f"через PNR_PROMPT_FILE={cfg.prompt_file.name}."
            )
            main_resp = generate_with_policy(
                cfg=cfg,
                options=options,
                limiter=limiter,
                step_name="main",
                prompt=main_prompt_text,
                primary_model=options.model_main,
                fallback_models=options.model_main_fallbacks,
            )
            main_json_str = JsonFinder.extract_first_json(main_resp)

            if not main_json_str:
                issues.append("main: JSON не найден в ответе LLM, использована fallback-структура.")
                logger.warning("Не удалось сгенерировать основной JSON, использована fallback-структура.")
                main_data = main_default
                save_debug_text(out_dir, "validated_invalid.json.txt", main_resp)
            else:
                main_data = safe_json_loads(main_json_str, default_value=main_default)
                if main_data == main_default and main_json_str != json.dumps(main_default, ensure_ascii=False, indent=2):
                    warn_invalid_json(
                        out_dir,
                        step_name="main",
                        filename="validated_invalid.json.txt",
                        raw_text=main_json_str,
                        error_text="Использована fallback-структура validated.json.",
                        issues=issues,
                    )

        try:
            main_data = fix_ferp_structure(ensure_pipeline_json_shape(main_data, fallback_project_name=project_name))
            if options.skip_cables:
                main_data = strip_cable_artifacts(main_data)
        except Exception as e:
            issues.append(f"fix_ferp_structure: {e}")
            logger.error(f"Ошибка при фиксе JSON: {e}")
            main_data = ensure_pipeline_json_shape(main_data, fallback_project_name=project_name)
            if options.skip_cables:
                main_data = strip_cable_artifacts(main_data)

        validated_path.write_text(json.dumps(main_data, ensure_ascii=False, indent=2), encoding="utf-8")

        logger.info("Шаг 5: Обоснование коэффициентов...")
        try:
            enrich_rationale_for_folder(out_dir)
        except Exception as e:
            issues.append(f"rationale: {e}")
            logger.error(f"Ошибка обогащения (rationale): {e}")

        logger.info("Шаг 4: Объединение данных...")
        if cables_json_path.exists() and not options.skip_cables:
            try:
                merged_path_str = merge_files(str(validated_path), str(cables_json_path), do_validate=True)
                merged_path = Path(merged_path_str)
                validated_path.write_text(merged_path.read_text(encoding="utf-8"), encoding="utf-8")
                try:
                    main_data = ensure_pipeline_json_shape(
                        safe_json_loads(validated_path.read_text(encoding="utf-8"), default_value=main_data),
                        fallback_project_name=project_name,
                    )
                except Exception as e:
                    issues.append(f"report_main_reload: {e}")
                    logger.warning(f"Не удалось перечитать merged validated.json для отчета: {e}")
            except Exception as e:
                issues.append(f"merge: {e}")
                logger.error(f"Ошибка слияния: {e}")
        elif options.skip_cables:
            logger.info("Шаг merge кабелей пропущен, так как SCRIPT_SKIP_CABLES=True.")

        logger.info("Шаг 5.1: Обновление отчета...")
        try:
            report_payload = build_report_entry_payload(source_path.name, main_data)
            report_payload_path = save_report_payload(settings, project_name, report_payload)
            logger.info(f"Промежуточный report payload сохранен: {report_payload_path}")
            append_report_entry(settings.output_base / "report.xlsx", report_payload)
        except Exception as e:
            issues.append(f"report: {e}")
            logger.warning(f"Не удалось обновить report.xlsx: {e}")

        logger.info("Шаг 6: Генерация документов...")
        try:
            render_pnr_for_object(out_dir)
        except Exception as e:
            status = "render_error"
            issues.append(f"render: {e}")
            logger.exception(f"Ошибка рендера: {e}")
        else:
            logger.success(f"Готово: {project_name}")
            if settings.move_source_files:
                move_file_to(source_path, settings.processed_dir)
    finally:
        append_journal_entry(
            settings,
            {
                "timestamp": journal_started_at,
                "project": project_name,
                "source_file": str(source_path),
                "status": "warning" if status == "success" and issues else status,
                "action": selected_action,
                "llm_provider": options.llm_provider,
                "equipment_model": options.model_equipment,
                "cables_model": options.model_cables,
                "main_model": options.model_main,
                "output_dir": str(out_dir),
                "issues": issues,
            },
        )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Автоматическая обработка PDF/XLSX/JSON для ПНР.")
    parser.add_argument("--mode", choices=["once", "file"], default="once",
                        help="once: обработать текущие PDF/XLSX/JSON в папке один раз; file: обработать конкретные файлы.")
    parser.add_argument("--file", dest="files", action="append",
                        help="Путь к PDF/XLSX/JSON для режима file. Можно указать несколько раз.")
    parser.add_argument("--watch-dir", type=Path, default=DEFAULT_WATCH_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_BASE)
    parser.add_argument("--processed-dir", type=Path, default=DEFAULT_PROCESSED_DIR)
    parser.add_argument("--error-dir", type=Path, default=DEFAULT_ERROR_DIR)
    parser.add_argument("--poll-interval", type=int, default=5)
    parser.add_argument("--action", choices=["full", "render", "skip", "rebuild", "reask_cables"], default="full",
                        help="Действие по умолчанию для каждого файла.")
    parser.add_argument("--spec-pages", help="Страницы спецификации, например 2-5,8.")
    parser.add_argument("--cable-pages", help="Страницы кабельного журнала, например 12-15.")
    parser.add_argument("--spec-sheets", help="Листы спецификации для XLSX, например Спецификация,Sheet2.")
    parser.add_argument("--cable-sheets", help="Листы кабельного журнала для XLSX, например Кабели,Sheet3.")
    parser.add_argument("--force-cables-regen", action="store_true",
                        help="Перегенерировать cables_parsed.json даже если файл уже существует.")
    parser.add_argument("--rebuild-no-llm", action="store_true",
                        help="Пересобрать validated/render без запросов к LLM, используя существующие JSON/артефакты где возможно.")
    parser.add_argument("--reask-cables", action="store_true",
                        help="Ещё раз переспросить только кабельный журнал, переиспользуя существующий equipment_raw.json и пересобирая финал без equipment/main LLM.")
    parser.add_argument("--llm-provider", choices=["gemini", "openrouter", "ollama"], default=DEFAULT_LLM_PROVIDER,
                        help="Провайдер LLM для equipment/cables/main.")
    parser.add_argument("--model-equipment", default=DEFAULT_MODEL_EQUIPMENT,
                        help="Модель для шага анализа оборудования.")
    parser.add_argument("--model-cables", default=DEFAULT_MODEL_CABLES,
                        help="Модель для шага анализа кабельного журнала.")
    parser.add_argument("--model-main", default=DEFAULT_MODEL_MAIN,
                        help="Модель для шага сборки итогового JSON.")
    parser.add_argument("--model-rationale", default=DEFAULT_MODEL_RATIONALE,
                        help="Зарезервировано под шаг rationale.")
    parser.add_argument("--model-equipment-fallbacks", default="",
                        help="Fallback модели для equipment через запятую.")
    parser.add_argument("--model-cables-fallbacks", default="",
                        help="Fallback модели для cables через запятую.")
    parser.add_argument("--model-main-fallbacks", default="",
                        help="Fallback модели для main через запятую.")
    parser.add_argument("--llm-min-interval-sec", type=float, default=1200.0,
                        help="Минимальная пауза между LLM-запросами. По умолчанию 1200 секунд (20 минут).")
    parser.add_argument("--llm-max-retries-per-model", type=int, default=3,
                        help="Количество повторов на одну модель.")
    parser.add_argument("--llm-backoff-sec", type=float, default=3.0,
                        help="Базовая задержка ретрая.")
    parser.add_argument("--llm-backoff-multiplier", type=float, default=1.8,
                        help="Множитель задержки ретрая.")
    parser.add_argument("--queue-strategy", choices=["name", "size_asc", "size_desc", "mtime"], default="name",
                        help="Порядок очереди файлов.")
    parser.add_argument("--no-interactive", action="store_true",
                        help="Отключить вопросы в консоли и работать только по параметрам/автопоиску.")
    parser.add_argument("--no-move", action="store_true",
                        help="Не перемещать исходные файлы после обработки.")
    parser.add_argument("--interactive-wizard", action="store_true",
                        help="Перед запуском задать параметры через мастер в консоли.")
    return parser


def build_settings_from_args(args: argparse.Namespace) -> tuple[PipelineSettings, RunOptions]:
    def parse_fallbacks(raw: str) -> tuple[str, ...]:
        return tuple(chunk.strip() for chunk in (raw or "").split(",") if chunk.strip())

    settings = PipelineSettings(
        watch_dir=args.watch_dir,
        output_base=args.output_dir,
        processed_dir=args.processed_dir,
        error_dir=args.error_dir,
        poll_interval=max(args.poll_interval, 1),
        move_source_files=not args.no_move,
    )
    options = RunOptions(
        action=args.action,
        interactive=not args.no_interactive,
        spec_pages=args.spec_pages,
        cable_pages=args.cable_pages,
        spec_sheets=args.spec_sheets,
        cable_sheets=args.cable_sheets,
        force_cables_regen=args.force_cables_regen,
        rebuild_no_llm=args.rebuild_no_llm,
        reask_cables=args.reask_cables,
        llm_provider=args.llm_provider,
        model_equipment=args.model_equipment,
        model_cables=args.model_cables,
        model_main=args.model_main,
        model_rationale=args.model_rationale,
        model_equipment_fallbacks=parse_fallbacks(args.model_equipment_fallbacks),
        model_cables_fallbacks=parse_fallbacks(args.model_cables_fallbacks),
        model_main_fallbacks=parse_fallbacks(args.model_main_fallbacks),
        llm_min_interval_sec=max(0.0, float(args.llm_min_interval_sec)),
        llm_max_retries_per_model=max(1, int(args.llm_max_retries_per_model)),
        llm_backoff_sec=max(0.0, float(args.llm_backoff_sec)),
        llm_backoff_multiplier=max(1.0, float(args.llm_backoff_multiplier)),
        queue_strategy=args.queue_strategy,
    )
    return settings, options


def apply_script_run_settings(
    settings: PipelineSettings,
    options: RunOptions,
    mode: str,
    files: list[Path],
) -> tuple[PipelineSettings, RunOptions, str, list[Path]]:
    if not USE_SCRIPT_RUN_SETTINGS:
        return settings, options, mode, files

    mode = "once" if SCRIPT_MODE == "watch" else SCRIPT_MODE
    files = [Path(path) for path in SCRIPT_FILES]

    options.action = SCRIPT_ACTION
    options.interactive = SCRIPT_INTERACTIVE
    options.rebuild_no_llm = SCRIPT_REBUILD_NO_LLM
    options.reask_cables = SCRIPT_REASK_CABLES
    options.llm_provider = SCRIPT_LLM_PROVIDER
    options.model_equipment = SCRIPT_MODEL_EQUIPMENT
    options.model_cables = SCRIPT_MODEL_CABLES
    options.model_main = SCRIPT_MODEL_MAIN
    options.model_rationale = SCRIPT_MODEL_RATIONALE
    options.model_equipment_fallbacks = SCRIPT_FALLBACK_MODELS_EQUIPMENT
    options.model_cables_fallbacks = SCRIPT_FALLBACK_MODELS_CABLES
    options.model_main_fallbacks = SCRIPT_FALLBACK_MODELS_MAIN
    options.llm_min_interval_sec = SCRIPT_LLM_MIN_INTERVAL_SEC
    options.llm_max_retries_per_model = SCRIPT_LLM_MAX_RETRIES_PER_MODEL
    options.llm_backoff_sec = SCRIPT_LLM_BACKOFF_SEC
    options.llm_backoff_multiplier = SCRIPT_LLM_BACKOFF_MULTIPLIER
    options.queue_strategy = SCRIPT_QUEUE_STRATEGY
    options.skip_cables = SCRIPT_SKIP_CABLES
    settings.move_source_files = SCRIPT_MOVE_SOURCE_FILES

    logger.info("Применены ручные настройки запуска из тела скрипта (USE_SCRIPT_RUN_SETTINGS=True).")
    logger.info(
        f"Run profile: mode={mode}, provider={options.llm_provider}, "
        f"models(eq/cab/main)=({options.model_equipment}/{options.model_cables}/{options.model_main}), "
        f"queue={options.queue_strategy}, min_interval={options.llm_min_interval_sec}s, "
        f"rebuild_no_llm={options.rebuild_no_llm}, reask_cables={options.reask_cables}, "
        f"skip_cables={options.skip_cables}"
    )
    return settings, options, mode, files


def run_interactive_wizard(
    settings: PipelineSettings,
    options: RunOptions,
    mode: str,
    files: list[Path],
) -> tuple[PipelineSettings, RunOptions, str, list[Path]]:
    selected_mode = prompt_choice(
        "Режим запуска:",
        {"1": "Один проход по папке", "2": "Обработать конкретные файлы"},
        default="1" if mode == "once" else "2",
    )
    mode = {"1": "once", "2": "file"}.get(selected_mode, mode)

    watch_dir_input = prompt_text("Папка с PDF/XLSX/JSON", str(settings.watch_dir))
    output_dir_input = prompt_text("Папка результата", str(settings.output_base))
    processed_dir_input = prompt_text("Папка processed", str(settings.processed_dir))
    error_dir_input = prompt_text("Папка errors", str(settings.error_dir))
    action_raw = prompt_choice(
        "Действие по умолчанию для каждого файла:",
        {
            "1": "Полный цикл",
            "2": "Только рендер",
            "3": "Пропуск",
            "4": "Пересобрать без LLM",
            "5": "Переспросить только кабельный журнал",
        },
        default=(
            "1" if options.action == "full"
            else "2" if options.action == "render"
            else "3" if options.action == "skip"
            else "4" if options.action == "rebuild"
            else "5" if options.action == "reask_cables"
            else "1"
        ),
    )

    if mode == "file":
        files_input = prompt_text("PDF/XLSX/JSON файлы через ';'", ";".join(str(path) for path in files))
        files = [Path(chunk.strip()) for chunk in files_input.split(";") if chunk.strip()]

    spec_pages = prompt_text("Страницы спецификации PDF", options.spec_pages or "")
    cable_pages = prompt_text("Страницы кабельного журнала PDF", options.cable_pages or "")
    spec_sheets = prompt_text("Листы спецификации XLSX", options.spec_sheets or "")
    cable_sheets = prompt_text("Листы кабельного журнала XLSX", options.cable_sheets or "")
    llm_provider = prompt_text("LLM provider (gemini/openrouter/ollama)", options.llm_provider)
    model_equipment = prompt_text("Модель для оборудования", options.model_equipment)
    model_cables = prompt_text("Модель для кабелей", options.model_cables)
    model_main = prompt_text("Модель для основного JSON", options.model_main)
    model_rationale = prompt_text("Модель для rationale (резерв)", options.model_rationale)
    move_files = prompt_text("Перемещать исходные файлы после обработки? yes/no", "yes").lower() != "no"

    settings = PipelineSettings(
        watch_dir=Path(watch_dir_input),
        output_base=Path(output_dir_input),
        processed_dir=Path(processed_dir_input),
        error_dir=Path(error_dir_input),
        poll_interval=settings.poll_interval,
        move_source_files=move_files,
    )
    options = RunOptions(
        action=resolve_action(action_raw),
        interactive=True,
        spec_pages=spec_pages or None,
        cable_pages=cable_pages or None,
        spec_sheets=spec_sheets or None,
        cable_sheets=cable_sheets or None,
        force_cables_regen=options.force_cables_regen,
        rebuild_no_llm=options.rebuild_no_llm or resolve_action(action_raw) == "rebuild",
        reask_cables=options.reask_cables or resolve_action(action_raw) == "reask_cables",
        llm_provider=llm_provider,
        model_equipment=model_equipment,
        model_cables=model_cables,
        model_main=model_main,
        model_rationale=model_rationale,
    )
    return settings, options, mode, files


def sort_source_files(files: list[Path], strategy: str) -> list[Path]:
    if strategy == "size_asc":
        return sorted(files, key=lambda p: p.stat().st_size if p.exists() else 0)
    if strategy == "size_desc":
        return sorted(files, key=lambda p: p.stat().st_size if p.exists() else 0, reverse=True)
    if strategy == "mtime":
        return sorted(files, key=lambda p: p.stat().st_mtime if p.exists() else 0)
    return sorted(files, key=lambda p: p.name.lower())


def collect_source_files(mode: str, settings: PipelineSettings, files: Iterable[Path], queue_strategy: str = "name") -> list[Path]:
    if mode == "file":
        return sort_source_files([Path(path) for path in files], queue_strategy)
    ignored_names = {"cables_parsed.json", "validated.json", "package.json", "settings.json"}
    collected = list(
        list(settings.watch_dir.glob("*.pdf"))
        + list(settings.watch_dir.glob("*.xlsx"))
        + [
            path for path in settings.watch_dir.glob("*.json")
            if path.name not in ignored_names and not path.name.endswith(".error.txt")
        ]
    )
    return sort_source_files(collected, queue_strategy)


def main_loop(settings: PipelineSettings, options: RunOptions, mode: str, files: list[Path] | None = None):
    # Настройка логгера в файл
    log_file = Path("pipeline.log")
    logger.add(log_file, rotation="10 MB", level="INFO")

    if mode == "watch":
        logger.warning("Режим watch отключен. Принудительно переключаюсь на once.")
        mode = "once"

    logger.info(f"Режим запуска: {mode}")
    logger.info(f"Папка входа: {settings.watch_dir}")
    logger.info(f"Папка дневника: {settings.output_base / JOURNAL_DIR_NAME}")
    settings.watch_dir.mkdir(parents=True, exist_ok=True)
    settings.error_dir.mkdir(parents=True, exist_ok=True)
    settings.output_base.mkdir(parents=True, exist_ok=True)

    # Проверка ключей перед стартом
    cfg = Config.load()
    provider = (options.llm_provider or "").strip().lower()
    if provider == "gemini" and not cfg.gemini_api_keys:
        logger.critical("Gemini API ключи не найдены! Остановка.")
        return
    if provider == "openrouter" and not cfg.openrouter_api_key:
        logger.critical("OpenRouter API ключ не найден! Остановка.")
        return
    if provider not in {"gemini", "openrouter", "ollama"}:
        logger.critical(f"Неподдерживаемый LLM provider: {options.llm_provider}")
        return

    files = files or []
    limiter = LLMRateLimiter(options.llm_min_interval_sec)
    if SCRIPT_USE_FIRST_START_DELAY:
        startup_delay_sec, yakutsk_now, yakutsk_target = get_seconds_until_next_scheduled_start(
            SCRIPT_FIRST_START_TZ,
            SCRIPT_FIRST_START_HOUR,
            SCRIPT_FIRST_START_MINUTE,
        )
        logger.info(
            f"Первый запуск по {SCRIPT_FIRST_START_TZ}: сейчас "
            f"{yakutsk_now.strftime('%Y-%m-%d %H:%M:%S %z')}, старт в "
            f"{yakutsk_target.strftime('%Y-%m-%d %H:%M:%S %z')}"
        )
        visible_sleep(
            startup_delay_sec,
            f"Ожидание первого старта до {SCRIPT_FIRST_START_HOUR:02d}:{SCRIPT_FIRST_START_MINUTE:02d} {SCRIPT_FIRST_START_TZ}",
        )
    else:
        logger.info("Стартовая задержка отключена (SCRIPT_USE_FIRST_START_DELAY=False).")

    source_files = collect_source_files(mode, settings, files, options.queue_strategy)
    if not source_files:
        logger.info("Файлы PDF/XLSX/JSON для обработки не найдены.")
        return

    for source_file in source_files:
        try:
            process_source_file(source_file, settings, options, limiter)
        except Exception as e:
            logger.exception(f"Критическая ошибка обработки {source_file.name}: {e}")
            if settings.move_source_files:
                move_file_to(source_file, settings.error_dir)


if __name__ == "__main__":
    parser = build_parser()
    args = parser.parse_args()
    settings, options = build_settings_from_args(args)
    files = [Path(path) for path in (args.files or [])]
    mode = args.mode
    settings, options, mode, files = apply_script_run_settings(settings, options, mode, files)

    if args.interactive_wizard:
        settings, options, mode, files = run_interactive_wizard(settings, options, mode, files)

    main_loop(settings, options, mode, files)

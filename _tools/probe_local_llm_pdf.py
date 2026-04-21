"""Cable-journal probe for local Ollama using PDF input."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from cable_processing import build_empty_cable_payload
from cable_processing.core import classify_by_cable_mark, parse_pairs_or_cores
from config import Config
from extractor.json_utils import JsonFinder
from llm.ollama_client import OllamaLLM
from llm.openrouter_client import OpenRouterLLM

# --- IDE/RUN НАСТРОЙКИ ---
USE_RUN_SETTINGS = True
RUN_PDF_FILE = r"c:\Users\n.kudrya\Documents\Работа\Гок Озерный\журнал\СВН_ВЖК_Озёрное_07.10.2022.pdf" 
RUN_PAGES = ""
RUN_MODEL = "qwen3.5:9b"
RUN_HOST = "http://localhost:11434"
RUN_MAX_CHARS_PER_PAGE = 10000
RUN_AUTO_FIND_CABLE_SECTION = True
RUN_SEND_TO_OLLAMA = True
RUN_LLM_RETRIES = 3
RUN_OPENROUTER_FALLBACK_MODEL = "openrouter/free"


CABLE_PAGE_PROMPT = """
Ты — инженер ПНР. Ниже текст ОДНОЙ страницы кабельного журнала из PDF.

Твоя задача:
1. Найти только реальные строки кабельных линий.
2. Не выдумывать данные.
3. Если на странице кабельных строк нет, вернуть пустой JSON-массив `[]`.
4. Вернуть JSON-массив объектов такого вида:
[
  {{
    "trace_id": "K1.1",
    "start_point": "Откуда",
    "end_point": "Куда",
    "cable_mark": "UTP",
    "length_m": 15.0,
  }}
]

Правила фильтрации (ОЧЕНЬ ВАЖНО):
1. Возвращай только JSON.
2. Не добавляй markdown.
3. Не включай заголовки таблиц и мусорные строки.
4. Длины должны быть числами.
5. Каждый объект должен содержать только ключи:
   "trace_id", "start_point", "end_point", "cable_mark", "length_m".
6. Обязательно: минимизируй количество ключей. Возвращай строго валидный JSON без лишнего текста.
7. Игнорируй штампы чертежей, фамилии, даты и названия проектов.
8. Игнорируй заголовки помещений/зданий (например, "3.9 Административно-бытовой корпус").
9. Игнорируй строки промежуточных итогов (где есть только марка и сумма длин).
10. Бери ТОЛЬКО те строки, где явно есть "Начало" (Откуда) и "Конец" (Куда).

ТЕКСТ СТРАНИЦЫ:
{page_text}
"""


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


def resolve_pdf_argument(raw_pdf: str | None) -> Path:
    if raw_pdf:
        return Path(raw_pdf)
    run_pdf = RUN_PDF_FILE.strip() if USE_RUN_SETTINGS else ""
    if run_pdf:
        return Path(run_pdf)
    probe_pdf = os.getenv("PNR_PROBE_PDF", "").strip()
    if probe_pdf:
        return Path(probe_pdf)
    raise FileNotFoundError(
        "PDF не указан. Для запуска кнопкой Run заполни RUN_PDF_FILE "
        "или задай переменную окружения PNR_PROBE_PDF."
    )


def estimate_tokens(text: str) -> int:
    compact = " ".join(text.split())
    if not compact:
        return 0
    return max(1, round(len(compact) / 4))


def clean_page_text(page_text: str) -> str:
    cleaned = page_text.replace("\r", "\n")
    cleaned = re.sub(r"^---\s*Страница\s+\d+\s*---\s*", "", cleaned, flags=re.IGNORECASE)
    stamp_marker = re.compile(
        r"^\s*изм\.?\s*кол\.?\s*уч\.?\s*лист\s*№?\s*док\.?\s*подп\.?\s*дата\s*$",
        flags=re.IGNORECASE | re.MULTILINE,
    )
    marker_match = stamp_marker.search(cleaned)
    if marker_match:
        cleaned = cleaned[:marker_match.start()]
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def to_float_or_zero(value: object) -> float:
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    raw = str(value).strip().replace(",", ".")
    if not raw:
        return 0.0
    match = re.search(r"-?\d+(?:\.\d+)?", raw)
    if not match:
        return 0.0
    try:
        return float(match.group(0))
    except (TypeError, ValueError):
        return 0.0


def extract_pages_from_pdf(pdf_path: Path, page_range: Optional[list[int]] = None) -> list[dict]:
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError("pdfplumber не установлен. Установи пакет: pip install pdfplumber") from exc

    pages_payload: list[dict] = []
    with pdfplumber.open(pdf_path) as pdf:
        selected_pages = page_range if page_range else list(range(len(pdf.pages)))
        for page_idx in selected_pages:
            if page_idx >= len(pdf.pages):
                continue
            page_text = pdf.pages[page_idx].extract_text() or ""
            pages_payload.append(
                {
                    "page_number": page_idx + 1,
                    "text": f"--- Страница {page_idx + 1} ---\n{page_text}".strip(),
                }
            )
    return pages_payload


def extract_cable_pages_smart(pdf_path: Path) -> tuple[list[dict], str]:
    try:
        import pdfplumber
    except ImportError as exc:
        raise RuntimeError("pdfplumber не установлен. Установи пакет: pip install pdfplumber") from exc

    def fix_mojibake(text: str) -> str:
        if not text:
            return ""
        try:
            return text.encode("cp1252").decode("cp1251")
        except Exception:
            return text

    pages_data: list[dict] = []
    with pdfplumber.open(pdf_path) as pdf:
        total_pages = len(pdf.pages)
        for page in pdf.pages:
            raw_text = page.extract_text() or ""
            fixed_text = fix_mojibake(raw_text)

            ru_chars_raw = sum(1 for c in raw_text if "а" <= c.lower() <= "я")
            ru_chars_fixed = sum(1 for c in fixed_text if "а" <= c.lower() <= "я")
            is_broken = ru_chars_fixed > ru_chars_raw and ru_chars_fixed > 10

            search_text = fixed_text.lower() if is_broken else raw_text.lower()
            pages_data.append(
                {
                    "text_flat": search_text.replace("\n", " "),
                    "is_broken": is_broken,
                }
            )

        logger.info(f"Всего страниц в PDF: {total_pages}")
        broken_count = sum(1 for p in pages_data if p["is_broken"])
        if broken_count > 0:
            logger.warning(f"Обнаружено {broken_count} страниц с битой кодировкой. Будет применено автоисправление.")

        cable_keywords = ["кабельный журнал", "cable schedule"]
        spec_keywords = ["пецификация", "specifications"]
        strict_spec_headers = [
            "поставщик", "код продук", "код оборуд", "завод", "масса", "тип, марка",
            "обозначение", "кол."
        ]
        forbidden_for_spec = ["эскизная схема", "схема размещения"]
        spec_table_markers = [
            "тип, марка, обозначение документа",
            "наименование и техническая характеристика",
            "спецификация оборудования по разделу",
            "ед. измере",
        ]
        cable_header_markers = [
            "трасса кабель",
            "кабель, провод",
            "участок трассы кабеля",
            "маркировка кабеля",
            "начало конец",
            "длина кабеля",
            "число и сечение жил",
        ]
        cable_header_strong_markers = [
            "маркировка кабеля",
            "участок трассы кабеля",
            "начало конец",
            "трасса кабель",
        ]

        def find_start_index(pages_data_local, keywords, is_spec: bool = False) -> int:
            offset = 3 if len(pages_data_local) > 10 else 0
            for kw in keywords:
                for i in range(offset, len(pages_data_local)):
                    text = pages_data_local[i]["text_flat"]
                    if kw in text:
                        if is_spec:
                            found_stop = [stop for stop in forbidden_for_spec if stop in text]
                            if found_stop:
                                logger.warning(
                                    f"Стр {i + 1}: Найдено '{kw}', но есть стоп-слово '{found_stop[0]}'. Пропуск."
                                )
                                continue
                            hits = [h for h in strict_spec_headers if h in text]
                            strong_hit = any(x in hits for x in ["поставщик", "код продук", "масса"])
                            if len(hits) < 2 and not strong_hit:
                                logger.warning(f"Стр {i + 1}: Найдено '{kw}', но мало колонок {hits}. Пропуск.")
                                continue
                            logger.success(f"Стр {i + 1}: Найдено '{kw}' + колонки {hits}. БЕРЕМ!")
                        return i
            return -1

        logger.info("--- Поиск Спецификации ---")
        spec_idx = find_start_index(pages_data, spec_keywords, is_spec=True)

        logger.info("--- Поиск Кабельного ---")
        cable_idx = find_start_index(pages_data, cable_keywords, is_spec=False)
        if cable_idx == -1:
            logger.warning("Точный заголовок кабельного журнала не найден. Ищу по шапке таблицы.")
            offset = 1 if len(pages_data) > 2 else 0
            for i in range(offset, len(pages_data)):
                text = pages_data[i]["text_flat"]
                hits = [marker for marker in cable_header_markers if marker in text]
                strong_hits = [marker for marker in cable_header_strong_markers if marker in text]
                if len(hits) >= 3 or len(strong_hits) >= 2:
                    cable_idx = i
                    logger.success(
                        f"Стр {i + 1}: Кабельный журнал найден по шапке таблицы. "
                        f"Совпадения: {hits}"
                    )
                    break

        cable_range = []
        if spec_idx != -1 and cable_idx != -1:
            if cable_idx < spec_idx:
                cable_range = range(cable_idx, spec_idx)
            else:
                cable_range = range(cable_idx, total_pages)
        elif cable_idx != -1:
            cable_range = range(cable_idx, total_pages)

        if cable_idx != -1 and cable_range:
            trimmed_range: list[int] = []
            for i in cable_range:
                text = pages_data[i]["text_flat"]
                if i > cable_idx and any(marker in text for marker in spec_table_markers):
                    logger.info(f"Стр {i + 1}: обнаружена шапка спецификации. Кабельный журнал заканчивается на стр {i}.")
                    break
                trimmed_range.append(i)
            cable_range = trimmed_range

        cable_pages: list[dict] = []
        for i in cable_range:
            txt = pdf.pages[i].extract_text() or ""
            if pages_data[i]["is_broken"]:
                txt = fix_mojibake(txt)
            cable_pages.append({"page_number": i + 1, "text": f"--- Страница {i + 1} ---\n{txt}".strip()})

    if cable_pages:
        logger.info(f"📋 ПЛАН ИЗВЛЕЧЕНИЯ КАБЕЛЕЙ: {[page['page_number'] for page in cable_pages]}")
        return cable_pages, "smart_range:cables"
    return [], "smart_range:none"


def extract_cable_pages(pdf_path: Path, page_range: Optional[list[int]], auto_find_cable_section: bool) -> tuple[list[dict], str]:
    if page_range:
        return extract_pages_from_pdf(pdf_path, page_range=page_range), "manual_pages"

    if auto_find_cable_section:
        try:
            cable_pages, source = extract_cable_pages_smart(pdf_path)
            if cable_pages:
                return cable_pages, source
        except Exception as exc:
            logger.warning(f"Ошибка автопоиска кабельного журнала: {exc}")
        return [], "smart_range:none"

    logger.warning("Автопоиск отключен. Будет отправлен весь PDF целиком.")
    return extract_pages_from_pdf(pdf_path, page_range=None), "full_pdf_explicit"


def calculate_totals(cable_sections: list[dict]) -> dict:
    totals = {
        "scs_lines": 0,
        "insulation_sections": 0,
        "link_lines": 0,
        "video_coax_lines": 0,
        "optical_lines": 0,
    }
    for section in cable_sections:
        system = (section.get("system") or "").lower()
        if system.startswith("scs") or system.startswith("скс") or section.get("is_scs_line"):
            totals["scs_lines"] += 1
        if section.get("needs_insulation_test"):
            totals["insulation_sections"] += 1
        if "связь" in system or "link" in system:
            totals["link_lines"] += 1
        if "коакс" in system or "coax" in system:
            totals["video_coax_lines"] += 1
        if "опт" in system or "оптика" in system or "opt" in system:
            totals["optical_lines"] += 1
    return totals


def normalize_raw_cable_rows(parsed: object) -> list[dict]:
    if not isinstance(parsed, list):
        return []

    rows: list[dict] = []
    for item in parsed:
        if not isinstance(item, dict):
            continue

        cable_mark = str(item.get("cable_mark") or "").strip()
        pairs_or_cores = int(item.get("pairs_or_cores") or 0)
        if pairs_or_cores <= 0:
            pairs_or_cores = parse_pairs_or_cores(cable_mark)

        row = {
            "trace_id": str(item.get("trace_id") or "").strip(),
            "start_point": str(item.get("start_point") or "").strip(),
            "end_point": str(item.get("end_point") or "").strip(),
            "cable_mark": cable_mark,
            "length_m": to_float_or_zero(item.get("length_m")),
            "pairs_or_cores": pairs_or_cores,
        }
        if not any(row.values()):
            continue
        rows.append(row)

    return rows


def merge_page_payloads(page_payloads: list[list[dict]], project_code: str) -> dict:
    merged = build_empty_cable_payload()
    merged["project"] = {"project_code": project_code, "project_title": project_code}

    seen_journal_keys: set[tuple] = set()
    next_id = 1

    for page_rows in page_payloads:
        for row in page_rows:
            if not isinstance(row, dict):
                continue
            length_m = to_float_or_zero(row.get("length_m"))
            cable_mark = str(row.get("cable_mark") or "").strip()
            pairs_or_cores = int(row.get("pairs_or_cores") or 0)
            if pairs_or_cores <= 0:
                pairs_or_cores = parse_pairs_or_cores(cable_mark)
            journal_key = (
                str(row.get("trace_id") or "").strip(),
                str(row.get("start_point") or "").strip(),
                str(row.get("end_point") or "").strip(),
                cable_mark,
                length_m,
            )
            if journal_key in seen_journal_keys:
                continue
            seen_journal_keys.add(journal_key)
            start_point = str(row.get("start_point") or "").strip()
            end_point = str(row.get("end_point") or "").strip()
            endpoints = f"{start_point} — {end_point}".strip(" —")
            cls = classify_by_cable_mark(cable_mark)

            merged["tables"]["cable_journal"].append(
                {
                    "trace_id": str(row.get("trace_id") or "").strip(),
                    "start_point": start_point,
                    "end_point": end_point,
                    "cable_mark": cable_mark,
                    "length_m": length_m,
                    "cable_type": cable_mark,
                    "pairs_or_cores": pairs_or_cores,
                    "notes": "",
                }
            )
            merged["tables"]["cable_sections"].append(
                {
                    "id": next_id,
                    "trace_id": str(row.get("trace_id") or "").strip(),
                    "system": cls.system,
                    "cable_type": cable_mark,
                    "length_m": length_m,
                    "pairs_or_cores": pairs_or_cores,
                    "endpoints": endpoints,
                    "is_scs_line": bool(cls.is_scs_line),
                    "needs_insulation_test": bool(cls.needs_insulation_test),
                    "rationale": "auto: by cable mark",
                }
            )
            next_id += 1

    merged["summaries"]["cable_sections_totals"] = calculate_totals(merged["tables"]["cable_sections"])
    return merged


def save_page_artifacts(out_dir: Path, page_number: int, page_text: str, prompt: str, response: str, meta: dict) -> None:
    page_label = f"page_{page_number:03d}" if page_number > 0 else "page_unknown"
    page_dir = out_dir / "pages" / page_label
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "text.txt").write_text(page_text, encoding="utf-8")
    (page_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    (page_dir / "response.txt").write_text(response, encoding="utf-8")
    (page_dir / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")


def generate_page_payload_with_retries(llm: OllamaLLM, prompt: str, attempts: int) -> tuple[str, dict, list[dict], str]:
    response = ""
    parsed_rows: list[dict] = []
    parse_status = "no_json"
    last_stats: dict = {}

    for attempt in range(1, max(1, attempts) + 1):
        response = llm.generate(prompt, format="json", think=False)
        last_stats = getattr(llm, "last_stats", {}) or {}
        extracted_json = JsonFinder.extract_first_json(response)
        parse_status = "no_json"

        if extracted_json:
            try:
                parsed_rows = normalize_raw_cable_rows(json.loads(extracted_json))
                return response, last_stats, parsed_rows, "ok"
            except json.JSONDecodeError:
                parse_status = "invalid_json"

        if attempt < attempts:
            logger.warning(f"Страница: невалидный JSON на попытке {attempt}/{attempts}. Повтор.")
            time.sleep(1.0)

    return response, last_stats, parsed_rows, parse_status


def generate_page_payload_with_openrouter(
    llm: OpenRouterLLM,
    prompt: str,
    attempts: int,
) -> tuple[str, dict, list[dict], str]:
    response = ""
    parsed_rows: list[dict] = []
    parse_status = "no_json"
    last_stats: dict = {}

    for attempt in range(1, max(1, attempts) + 1):
        response = llm.generate(
            prompt,
            response_format=None,
            system_message="Верни только валидный JSON-массив без markdown, пояснений и без тэгов think.",
        )
        extracted_json = JsonFinder.extract_first_json(response)
        parse_status = "no_json"
        last_stats = {
            "provider": "openrouter",
            "estimated_prompt_tokens": estimate_tokens(prompt),
            "context_tokens": estimate_tokens(prompt),
        }

        if extracted_json:
            try:
                parsed_rows = normalize_raw_cable_rows(json.loads(extracted_json))
                return response, last_stats, parsed_rows, "ok"
            except json.JSONDecodeError:
                parse_status = "invalid_json"

        if attempt < attempts:
            logger.warning(f"OpenRouter: невалидный JSON на попытке {attempt}/{attempts}. Повтор.")
            time.sleep(1.0)

    return response, last_stats, parsed_rows, parse_status


def main() -> None:
    parser = argparse.ArgumentParser(description="Подготовка prompt'ов для кабельного журнала PDF.")
    parser.add_argument("pdf", nargs="?", help="Путь к PDF.")
    parser.add_argument("--pages", help="Страницы PDF, например 12-15,18.")
    parser.add_argument("--model", help="Имя модели Ollama. По умолчанию берется из Run/.env.")
    parser.add_argument("--host", help="Хост Ollama. По умолчанию берется из Run/.env.")
    parser.add_argument("--max-chars-per-page", type=int, help="Максимум символов на одну страницу.")
    parser.add_argument("--output-dir", type=Path, help="Куда сохранить артефакты.")
    parser.add_argument("--no-auto-find-cables", action="store_true",
                        help="Не пытаться автоматически находить секцию кабельного журнала.")
    parser.add_argument("--send-to-ollama", action="store_true",
                        help="Реально отправить prompt в локальную Ollama. По умолчанию только preview.")
    parser.add_argument("--llm-retries", type=int, default=RUN_LLM_RETRIES,
                        help="Количество попыток для запроса к LLM при невалидном JSON.")
    args = parser.parse_args()

    cfg = Config.load()
    pdf_path = resolve_pdf_argument(args.pdf)
    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF не найден: {pdf_path}")

    pages_value = args.pages or (RUN_PAGES if USE_RUN_SETTINGS else "")
    model_name = args.model or (RUN_MODEL if USE_RUN_SETTINGS else "") or cfg.ollama_model
    host = args.host or (RUN_HOST if USE_RUN_SETTINGS else "") or cfg.ollama_host
    max_chars_per_page = args.max_chars_per_page if args.max_chars_per_page is not None else RUN_MAX_CHARS_PER_PAGE
    auto_find_cables = (not args.no_auto_find_cables) and (RUN_AUTO_FIND_CABLE_SECTION if USE_RUN_SETTINGS else True)
    send_to_ollama = args.send_to_ollama or ((RUN_SEND_TO_OLLAMA if USE_RUN_SETTINGS else False))
    llm_retries = max(1, int(args.llm_retries))

    page_range = parse_page_range(pages_value) if pages_value else None
    cable_pages, text_source = extract_cable_pages(pdf_path, page_range, auto_find_cables)
    if not cable_pages:
        raise RuntimeError("Не удалось извлечь страницы кабельного журнала из PDF.")

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = args.output_dir or (cfg.output_dir / "_probes" / f"{pdf_path.stem}_cables_{timestamp}")
    out_dir.mkdir(parents=True, exist_ok=True)

    logger.info(f"PDF: {pdf_path}")
    logger.info(f"Режим: {'send_to_ollama' if send_to_ollama else 'prompt_preview_only'}")
    logger.info(f"Ollama host={host}, model={model_name}")
    logger.info(f"Источник текста: {text_source}, страниц={len(cable_pages)}")
    logger.info(f"Артефакты прогона: {out_dir}")

    llm = OllamaLLM(host=host, model=model_name, token=cfg.ollama_token) if send_to_ollama else None
    openrouter_model = cfg.openrouter_models.get(RUN_OPENROUTER_FALLBACK_MODEL, RUN_OPENROUTER_FALLBACK_MODEL)
    openrouter_llm = (
        OpenRouterLLM(openrouter_model, cfg.openrouter_api_key, cfg.openrouter_base_url)
        if send_to_ollama and cfg.openrouter_api_key
        else None
    )
    merged_page_payloads: list[list[dict]] = []
    pages_meta: list[dict] = []
    total_prompt_chars = 0
    total_estimated_prompt_tokens = 0

    for index, page_payload in enumerate(cable_pages, start=1):
        page_number = int(page_payload.get("page_number") or index)
        page_text = str(page_payload.get("text") or "").strip()
        if not page_text:
            continue

        cleaned_text = clean_page_text(page_text)
        trimmed_text = cleaned_text[: max(1, max_chars_per_page)]
        prompt = CABLE_PAGE_PROMPT.format(page_text=trimmed_text)
        parsed_rows: list[dict] = []
        estimated_prompt_tokens = estimate_tokens(prompt)
        total_prompt_chars += len(prompt)
        total_estimated_prompt_tokens += estimated_prompt_tokens
        response = ""
        stats = {
            "estimated_prompt_tokens": estimated_prompt_tokens,
            "context_tokens": estimated_prompt_tokens,
        }
        parse_status = "not_sent"
        response_provider = "preview"

        if send_to_ollama and openrouter_llm is not None:
            response, stats, parsed_rows, parse_status = generate_page_payload_with_openrouter(
                openrouter_llm, prompt, llm_retries
            )
            response_provider = "openrouter"
            if parse_status != "ok" and llm is not None:
                logger.warning(f"Стр {page_number}: OpenRouter не дал валидный результат. Перехожу на локальную Ollama.")
                response, stats, parsed_rows, parse_status = generate_page_payload_with_retries(llm, prompt, llm_retries)
                stats.setdefault("estimated_prompt_tokens", estimated_prompt_tokens)
                response_provider = "ollama"
        elif send_to_ollama and llm is not None:
            response, stats, parsed_rows, parse_status = generate_page_payload_with_retries(llm, prompt, llm_retries)
            stats.setdefault("estimated_prompt_tokens", estimated_prompt_tokens)
            response_provider = "ollama"

        page_meta = {
            "page_number": page_number,
            "page_text_chars": len(page_text),
            "cleaned_text_chars": len(cleaned_text),
            "trimmed_text_chars": len(trimmed_text),
            "prompt_chars": len(prompt),
            "prompt_lines": len(prompt.splitlines()),
            "estimated_prompt_tokens": estimated_prompt_tokens,
            "response_chars": len(response),
            "parse_status": parse_status,
            "ollama_stats": stats,
            "llm_retries": llm_retries,
            "raw_rows": len(parsed_rows),
            "send_to_ollama": send_to_ollama,
            "response_provider": response_provider,
        }
        pages_meta.append(page_meta)
        save_page_artifacts(out_dir, page_number, page_text, prompt, response, page_meta)
        if parse_status == "ok":
            merged_page_payloads.append(parsed_rows)

    merged_payload = merge_page_payloads(merged_page_payloads, project_code=pdf_path.stem)
    (out_dir / "cable_pages_meta.json").write_text(json.dumps(pages_meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "cables_parsed.json").write_text(json.dumps(merged_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "probe_meta.json").write_text(
        json.dumps(
                {
                    "pdf": str(pdf_path),
                    "pages": pages_value,
                    "model": model_name,
                    "host": host,
                    "send_to_ollama": send_to_ollama,
                    "openrouter_primary_enabled": openrouter_llm is not None,
                    "openrouter_primary_model": openrouter_model if openrouter_llm is not None else "",
                    "text_source": text_source,
                    "max_chars_per_page": max_chars_per_page,
                    "pages_found": len(cable_pages),
                    "total_prompt_chars": total_prompt_chars,
                    "total_estimated_prompt_tokens": total_estimated_prompt_tokens,
                    "pages_parsed_ok": len([item for item in pages_meta if item["parse_status"] == "ok"]),
                    "merged_cable_journal_rows": len(merged_payload["tables"]["cable_journal"]),
                    "merged_cable_sections_rows": len(merged_payload["tables"]["cable_sections"]),
                    "totals": merged_payload["summaries"]["cable_sections_totals"],
                },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\n" + "=" * 80)
    print("PROMPT PREVIEW" if not send_to_ollama else "LOCAL OLLAMA MODE")
    print(f"model: {model_name}")
    print(f"text_source: {text_source}")
    print(f"pages_found: {len(cable_pages)}")
    print(f"total_prompt_chars: {total_prompt_chars}")
    print(f"total_estimated_prompt_tokens: {total_estimated_prompt_tokens}")
    print(f"pages_parsed_ok: {len([item for item in pages_meta if item['parse_status'] == 'ok'])}")
    print(f"merged_cable_journal_rows: {len(merged_payload['tables']['cable_journal'])}")
    print(f"merged_cable_sections_rows: {len(merged_payload['tables']['cable_sections'])}")
    print(f"totals: {merged_payload['summaries']['cable_sections_totals']}")
    if pages_meta:
        first_stats = pages_meta[0].get("ollama_stats") or {}
        print(
            "first_page_tokens: "
            f"estimated_prompt={pages_meta[0].get('estimated_prompt_tokens')} | "
            f"prompt={first_stats.get('prompt_tokens')} | "
            f"completion={first_stats.get('completion_tokens')} | "
            f"context_used={first_stats.get('context_tokens')}"
        )
    print("=" * 80)
    print(f"Артефакты сохранены: {out_dir}")


if __name__ == "__main__":
    main()

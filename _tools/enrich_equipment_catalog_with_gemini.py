"""Enrich clean equipment catalog with channels and FERP/work data using Gemini."""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

from google import genai
from google.genai import types

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from config import Config
from extractor.json_utils import JsonFinder
from _tools.build_equipment_clean_db import main as build_clean_db_main


USE_RUN_SETTINGS = True
RUN_INPUT_DB = Path(r"c:\temp\3\Output\_journal\equipment_clean_db.json")
RUN_OUTPUT_JSON = Path(r"c:\temp\3\Output\_journal\equipment_catalog_enriched.json")
RUN_OUTPUT_JSONL = Path(r"c:\temp\3\Output\_journal\equipment_catalog_enriched.jsonl")
RUN_OUTPUT_PREVIEW_DIR = Path(r"c:\temp\3\Output\_journal\equipment_catalog_prompts")
RUN_MODEL = "gemini-3-flash-preview"
RUN_PROMPT_FILE = PROJECT_ROOT / "prompt_pnr_full.txt"  # <-----большой reference для Gemini cache
RUN_MIN_INTERVAL_SEC = 600.0  # <-----пауза между батчами Gemini
RUN_MAX_ITEMS = 0  # 0 = all
RUN_ONLY_MISSING = True
RUN_BATCH_SIZE = 20  # <-----сколько уникальных позиций отправлять в одном запросе
RUN_USE_GEMINI_CACHE = False  # True / False  <-----кэшируем общий методический prompt в Gemini
RUN_CACHE_TTL_SEC = 3600  # <-----TTL кэша Gemini в секундах
RUN_CACHE_DISPLAY_NAME = "equipment-catalog-methodology"
RUN_STOP_ON_QUOTA = True  # True / False  <-----при quota/rate limit останавливаемся и продолжаем со следующего старта
RUN_MAX_RETRIES = 4  # <-----сколько раз повторять запрос при 503/перегрузке Gemini
RUN_RETRY_BASE_DELAY_SEC = 20.0  # <-----базовая пауза между retry, дальше растет ступенчато


PROMPT_REFERENCE_COMPACT = """
Методика оценки оборудования для ПНР:

1. Все позиции уже валидны и требуют ПНР. Не решай заново, нужно ли оборудование для ПНР.
2. Для Ki:
- камера/матрица = 1 Ki на канал
- контроллер дверей/СКУД = Ki по числу дверей
- датчики/шлейфы/входы = Ki по числу входов
- пассивные элементы = Ki 0
3. Для Ku:
- релейные/силовые выходы = Ku по числу выходов
- ПО/сервер/шлюз/интерфейсный модуль = минимум Ku 1
- сетевое оборудование = Ku по портам + 1 на управление
- пассивные элементы = Ku 0
4. Для сетевого оборудования:
- если число портов явно указано, используй его
- если не указано, по умолчанию 16
- итог: Ki = число портов, Ku = число портов + 1
5. Работы:
- только ПНР-операции: настройка, параметрирование, тестирование, проверка, интеграция, опробование
- не монтажные работы
6. ФЕРп:
- подбирай только реально подходящие коды
- если уверенность низкая, ставь needs_manual_review=true
"""


ENRICHMENT_PROMPT_TEMPLATE = """
Ты работаешь как ведущий инженер ПНР по оборудованию.

=== UNIQUE_EQUIPMENT_ITEMS ===
{items_json}

Задача:
1. Для каждой позиции определи:
   - ki
   - ku
   - port_count
   - channel_count
   - channel_rationale
2. Для каждой позиции составь список работ по ПНР:
   - consolidated_work_items: массив коротких работ/операций
3. Для каждой позиции подбери ФЕРп:
   - ferp_items: массив объектов {{code, title, rationale}}
4. Для каждой позиции оцени уверенность:
   - confidence: число от 0 до 1
   - needs_manual_review: true/false

Правила:
- Позиция уже считается валидным ПНР-оборудованием.
- Не выдумывай то, чего нельзя разумно вывести из позиции.
- Если данных мало, ставь conservative значения и needs_manual_review=true.
- Если это сетевое оборудование, учитывай правило портов.
- Если это пассивное устройство, ki/ku могут быть 0.
- Работы должны быть в терминах ПНР, а не монтажа.
- Верни строго один валидный JSON без пояснений.
- Верни массив объектов той же длины, что и входной массив.
- В каждом объекте обязательно сохрани canonical_key из входных данных.

Формат ответа:
[
  {{
    "canonical_key": "...",
    "canonical_name": "...",
    "canonical_model_or_code": "...",
    "canonical_vendor": "...",
    "channel_assessment": {{
      "ki": 0,
      "ku": 0,
      "port_count": 0,
      "channel_count": 0,
      "channel_rationale": ""
    }},
    "consolidated_work_items": ["..."],
    "ferp_items": [
      {{
        "code": "",
        "title": "",
        "rationale": ""
      }}
    ],
    "confidence": 0.0,
    "needs_manual_review": true
  }}
]
"""


def wait_between_requests(seconds: float) -> None:
    if seconds <= 0:
        return
    print(f"[WAIT] Gemini pause: {seconds:.0f}s")
    time.sleep(seconds)


def ensure_clean_db_exists(path: Path) -> None:
    if path.exists():
        return
    build_clean_db_main()


def load_input_items(path: Path) -> list[dict]:
    ensure_clean_db_exists(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    items = payload.get("items") or []
    if not isinstance(items, list):
        raise ValueError("equipment_clean_db.json does not contain items[]")
    return [item for item in items if isinstance(item, dict)]


def load_existing_enrichment(output_json: Path) -> dict[str, dict]:
    if not output_json.exists():
        return {}
    payload = json.loads(output_json.read_text(encoding="utf-8"))
    items = payload.get("items") or []
    result: dict[str, dict] = {}
    for item in items:
        if isinstance(item, dict):
            canonical_key = str(item.get("canonical_key") or "").strip()
            if canonical_key:
                result[canonical_key] = item
    return result


def build_prompt(items: list[dict]) -> str:
    compact_items: list[dict] = []
    for item in items:
        compact_items.append(
            {
                "canonical_key": item.get("canonical_key"),
                "equipment_type": item.get("equipment_type"),
                "canonical_name": item.get("canonical_name"),
                "canonical_model_or_code": item.get("canonical_model_or_code"),
                "canonical_vendor": item.get("canonical_vendor"),
                "aliases": item.get("aliases"),
                "occurrences": item.get("occurrences"),
                "total_quantity": item.get("total_quantity"),
                "projects": item.get("projects"),
                "site_titles": item.get("site_titles"),
                "works": item.get("works"),
                "descriptions": item.get("descriptions"),
                "ferp": item.get("ferp"),
                "max_priority": item.get("max_priority"),
                "max_ki": item.get("max_ki"),
                "max_ku": item.get("max_ku"),
            }
        )
    return ENRICHMENT_PROMPT_TEMPLATE.format(items_json=json.dumps(compact_items, ensure_ascii=False, indent=2))


def load_cache_reference(prompt_file: Path) -> str:
    parts = [PROMPT_REFERENCE_COMPACT.strip()]
    if prompt_file.exists():
        prompt_full = prompt_file.read_text(encoding="utf-8").strip()
        if prompt_full:
            parts.append(prompt_full)
    return "\n\n=== EXTENDED_REFERENCE_FROM_PROMPT_FULL ===\n\n".join(part for part in parts if part)


def build_generate_config(cached_content_name: str | None) -> types.GenerateContentConfig:
    kwargs = {
        "temperature": 0.0,
        "response_mime_type": "application/json",
    }
    if cached_content_name:
        kwargs["cached_content"] = cached_content_name
    return types.GenerateContentConfig(**kwargs)


def create_reference_cache(
    client: genai.Client,
    *,
    model: str,
    prompt_reference: str,
) -> str | None:
    if not RUN_USE_GEMINI_CACHE:
        return None

    try:
        cache = client.caches.create(
            model=model,
            config=types.CreateCachedContentConfig(
                display_name=RUN_CACHE_DISPLAY_NAME,
                system_instruction=(
                    "Ты ведущий инженер ПНР. Используй закэшированную методику как справочник "
                    "для расчета Ki/Ku, портов, каналов, перечня ПНР-работ и ФЕРп."
                ),
                contents=[prompt_reference],
                ttl=f"{int(RUN_CACHE_TTL_SEC)}s",
            ),
        )
        print(f"[OK] Gemini cache created: {cache.name}")
        return cache.name
    except Exception as error:
        err = str(error)
        if "Cached content is too small" in err or "min_total_token_count" in err:
            print("[WARN] Gemini cache skipped: reference prompt is too small for explicit cache.")
            return None
        raise


def generate_with_gemini(
    client: genai.Client,
    *,
    model: str,
    cached_content_name: str | None,
    prompt: str,
) -> str:
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=build_generate_config(cached_content_name),
    )
    return response.text or "{}"


def is_quota_error(error: Exception) -> bool:
    err = str(error)
    err_lower = err.lower()
    return (
        "429" in err
        or "quota" in err_lower
        or "resource_exhausted" in err_lower
        or "rate limit" in err_lower
        or "too many requests" in err_lower
    )


def is_temporary_server_error(error: Exception) -> bool:
    err = str(error)
    err_lower = err.lower()
    return (
        "503" in err
        or "unavailable" in err_lower
        or "high demand" in err_lower
        or "server overloaded" in err_lower
    )


def compute_retry_delay(attempt_index: int) -> float:
    return RUN_RETRY_BASE_DELAY_SEC * max(1, attempt_index)


def parse_response(response_text: str) -> list[dict]:
    extracted = JsonFinder.extract_first_json(response_text)
    if not extracted:
        raise ValueError("Gemini did not return JSON")
    payload = json.loads(extracted)
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        raise ValueError("Gemini returned non-array JSON")
    result = [item for item in payload if isinstance(item, dict)]
    if not result:
        raise ValueError("Gemini returned empty array")
    return result


def chunk_items(items: list[dict], batch_size: int) -> list[list[dict]]:
    if batch_size <= 0:
        return [items]
    return [items[i:i + batch_size] for i in range(0, len(items), batch_size)]


def safe_slug(value: str, *, max_len: int = 80) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*]+', "_", value.strip())
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._ ")
    if not cleaned:
        cleaned = "item"
    return cleaned[:max_len]


def sanitize_enrichment(base_item: dict, payload: dict) -> dict:
    channel_assessment = payload.get("channel_assessment") or {}
    if not isinstance(channel_assessment, dict):
        channel_assessment = {}

    ferp_items = payload.get("ferp_items") or []
    if not isinstance(ferp_items, list):
        ferp_items = []
    normalized_ferp: list[dict] = []
    for item in ferp_items:
        if isinstance(item, dict):
            normalized_ferp.append(
                {
                    "code": str(item.get("code") or "").strip(),
                    "title": str(item.get("title") or "").strip(),
                    "rationale": str(item.get("rationale") or "").strip(),
                }
            )

    consolidated_work_items = payload.get("consolidated_work_items") or []
    if not isinstance(consolidated_work_items, list):
        consolidated_work_items = []

    return {
        "canonical_key": str(base_item.get("canonical_key") or "").strip(),
        "equipment_type": str(base_item.get("equipment_type") or "").strip(),
        "canonical_name": str(base_item.get("canonical_name") or "").strip(),
        "canonical_model_or_code": str(base_item.get("canonical_model_or_code") or "").strip(),
        "canonical_vendor": str(base_item.get("canonical_vendor") or "").strip(),
        "aliases": base_item.get("aliases") or {},
        "occurrences": int(base_item.get("occurrences") or 0),
        "total_quantity": int(base_item.get("total_quantity") or 0),
        "projects": base_item.get("projects") or [],
        "site_titles": base_item.get("site_titles") or [],
        "existing_examples": {
            "works": base_item.get("works") or [],
            "ferp": base_item.get("ferp") or [],
            "descriptions": base_item.get("descriptions") or [],
        },
        "channel_assessment": {
            "ki": int(channel_assessment.get("ki") or 0),
            "ku": int(channel_assessment.get("ku") or 0),
            "port_count": int(channel_assessment.get("port_count") or 0),
            "channel_count": int(channel_assessment.get("channel_count") or 0),
            "channel_rationale": str(channel_assessment.get("channel_rationale") or "").strip(),
        },
        "consolidated_work_items": [str(item).strip() for item in consolidated_work_items if str(item).strip()],
        "ferp_items": normalized_ferp,
        "confidence": float(payload.get("confidence") or 0.0),
        "needs_manual_review": bool(payload.get("needs_manual_review")),
    }


def write_output(output_json: Path, items: list[dict]) -> None:
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(
        json.dumps(
            {
                "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                "model": RUN_MODEL,
                "gemini_cache_enabled": RUN_USE_GEMINI_CACHE,
                "gemini_cache_active": bool(globals().get("_LAST_CACHE_NAME")),
                "items_count": len(items),
                "items": items,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def append_jsonl(output_jsonl: Path, item: dict) -> None:
    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")


def main() -> None:
    cfg = Config.load()
    if not cfg.gemini_api_keys:
        raise RuntimeError("GEMINI_API_KEYS не найдены в .env")

    input_items = load_input_items(RUN_INPUT_DB)
    existing_map = load_existing_enrichment(RUN_OUTPUT_JSON) if RUN_ONLY_MISSING else {}
    prompt_reference = load_cache_reference(RUN_PROMPT_FILE)
    client = genai.Client(api_key=cfg.gemini_api_keys[0])
    cached_content_name = create_reference_cache(
        client,
        model=RUN_MODEL,
        prompt_reference=prompt_reference,
    )
    globals()["_LAST_CACHE_NAME"] = cached_content_name

    output_items: list[dict] = []
    processed = 0
    quota_stop = False
    quota_error_message = ""
    pending_items: list[dict] = []

    for item in input_items:
        canonical_key = str(item.get("canonical_key") or "").strip()
        if not canonical_key:
            continue
        if RUN_ONLY_MISSING and canonical_key in existing_map:
            output_items.append(existing_map[canonical_key])
            continue
        pending_items.append(item)

    for batch_index, batch in enumerate(chunk_items(pending_items, RUN_BATCH_SIZE), start=1):
        batch_keys = [str(item.get("canonical_key") or "").strip() for item in batch if str(item.get("canonical_key") or "").strip()]
        if not batch_keys:
            continue

        batch_slug = f"batch_{batch_index:04d}_{safe_slug(batch_keys[0])}"
        prompt = build_prompt(batch)
        prompt_path = RUN_OUTPUT_PREVIEW_DIR / f"{batch_slug}.prompt.txt"
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        prompt_path.write_text(prompt, encoding="utf-8")

        response_text = ""
        for attempt in range(1, RUN_MAX_RETRIES + 1):
            try:
                response_text = generate_with_gemini(
                    client,
                    model=RUN_MODEL,
                    cached_content_name=cached_content_name,
                    prompt=prompt,
                )
                break
            except Exception as error:
                if RUN_STOP_ON_QUOTA and is_quota_error(error):
                    quota_stop = True
                    quota_error_message = str(error)
                    print(f"[STOP] Gemini quota/rate limit reached on batch: {batch_slug}")
                    break

                if is_temporary_server_error(error):
                    if attempt >= RUN_MAX_RETRIES:
                        quota_stop = True
                        quota_error_message = str(error)
                        print(f"[STOP] Gemini still unavailable after retries on batch: {batch_slug}")
                        break

                    delay = compute_retry_delay(attempt)
                    print(f"[RETRY] Gemini temporary 503/high-demand on batch {batch_slug}, attempt {attempt}/{RUN_MAX_RETRIES}, wait {delay:.0f}s")
                    time.sleep(delay)
                    continue

                raise

        if quota_stop:
            break
        response_path = RUN_OUTPUT_PREVIEW_DIR / f"{batch_slug}.response.txt"
        response_path.write_text(response_text, encoding="utf-8")

        payload_items = parse_response(response_text)
        payload_by_key = {
            str(payload.get("canonical_key") or "").strip(): payload
            for payload in payload_items
            if str(payload.get("canonical_key") or "").strip()
        }

        for item in batch:
            canonical_key = str(item.get("canonical_key") or "").strip()
            if not canonical_key:
                continue
            payload = payload_by_key.get(canonical_key)
            if payload is None:
                payload = {
                    "canonical_key": canonical_key,
                    "channel_assessment": {},
                    "consolidated_work_items": [],
                    "ferp_items": [],
                    "confidence": 0.0,
                    "needs_manual_review": True,
                }

            enriched_item = sanitize_enrichment(item, payload)
            output_items.append(enriched_item)
            append_jsonl(RUN_OUTPUT_JSONL, enriched_item)
            processed += 1
            print(f"[OK] enriched: {canonical_key}")

        write_output(RUN_OUTPUT_JSON, output_items)

        if RUN_MAX_ITEMS and processed >= RUN_MAX_ITEMS:
            break
        wait_between_requests(RUN_MIN_INTERVAL_SEC)

    if RUN_ONLY_MISSING:
        seen_keys = {str(item.get("canonical_key") or ""): item for item in output_items}
        for canonical_key, item in existing_map.items():
            if canonical_key not in seen_keys:
                output_items.append(item)

    output_items = sorted(
        output_items,
        key=lambda item: (
            str(item.get("equipment_type") or "").casefold(),
            str(item.get("canonical_name") or "").casefold(),
            str(item.get("canonical_model_or_code") or "").casefold(),
        ),
    )
    write_output(RUN_OUTPUT_JSON, output_items)

    print(f"[OK] total enriched items: {len(output_items)}")
    print(f"[OK] output json: {RUN_OUTPUT_JSON}")
    print(f"[OK] output jsonl: {RUN_OUTPUT_JSONL}")
    if quota_stop:
        print("[STOP] Прогон остановлен из-за квоты Gemini. Следующий запуск продолжит с пропущенных позиций.")
        print(f"[STOP] Last quota error: {quota_error_message}")


if __name__ == "__main__":
    main()

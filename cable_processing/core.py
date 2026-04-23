from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import openpyxl
import pandas as pd
from loguru import logger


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


def build_empty_cable_payload() -> Dict[str, Any]:
    return {
        "document_context": {},
        "project": {},
        "equipment": [],
        "tables": {
            "equipment_3_1": [],
            "calc_4_1": [],
            "ferp_4_2": [],
            "cable_sections": [],
            "cable_journal": [],
        },
        "summaries": {
            "cable_sections_totals": {
                "scs_lines": 0,
                "insulation_sections": 0,
                "link_lines": 0,
                "video_coax_lines": 0,
                "optical_lines": 0,
            },
            "notes": "",
        },
    }


def extract_excel_dump(path: Path) -> str:
    try:
        wb = openpyxl.load_workbook(path, data_only=True)
        text_lines = []
        for sheet in wb.worksheets:
            text_lines.append(f"--- Лист: {sheet.title} ---")
            for row in sheet.iter_rows(values_only=True):
                row_text = " | ".join([str(c).strip() for c in row if c is not None])
                if row_text:
                    text_lines.append(row_text)
        return "\n".join(text_lines)
    except Exception as exc:
        logger.error(f"Ошибка чтения Excel {path}: {exc}")
        return ""


def find_target_project_name(projects_dir: Path, cable_stem: str) -> str:
    if not projects_dir.exists():
        return cable_stem

    candidates = [
        f.stem for f in projects_dir.glob("*.json")
        if f.name not in ["package.json", "settings.json", "validated.json"]
    ]

    best_match = None
    best_len = 0
    cable_norm = cable_stem.lower().replace("_", " ").replace(".", " ")

    for proj_name in candidates:
        proj_norm = proj_name.lower().replace("_", " ").replace(".", " ")
        common = os.path.commonprefix([cable_norm, proj_norm])
        if len(common) > best_len and len(common) > 10:
            best_len = len(common)
            best_match = proj_name

    if best_match:
        logger.info(f"🔗 Сопоставлено: '{cable_stem}' -> Проект '{best_match}'")
        return best_match

    logger.warning(f"⚠️ Не найден JSON проекта для '{cable_stem}'. Использую имя файла как есть.")
    return cable_stem


def normalize_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and pd.isna(v):
        return ""
    s = str(v).strip()
    return "" if s.lower() == "nan" else s


def normalize_header(v: Any) -> str:
    text = normalize_text(v).lower()
    return re.sub(r"[^a-zа-я0-9]+", "", text)


def to_optional_float(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, float) and pd.isna(v):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.replace(",", ".").strip()
        try:
            return float(s)
        except ValueError:
            return None
    return None


def join_non_empty(parts: Iterable[str], sep: str = " ") -> str:
    return sep.join([p for p in parts if p]).strip()


_PAIRS_OR_CORES_RE = re.compile(r"(\d+)\s*x", re.IGNORECASE)
_ANY_NUMBER_RE = re.compile(r"(\d+)")


def parse_pairs_or_cores(cable_mark: str) -> int:
    if not isinstance(cable_mark, str) or not cable_mark.strip():
        return 1
    s = cable_mark.lower().replace("х", "x")
    match = _PAIRS_OR_CORES_RE.search(s)
    if match:
        return int(match.group(1))
    match = _ANY_NUMBER_RE.search(s)
    if match:
        return int(match.group(1))
    return 1


@dataclass(frozen=True)
class Classification:
    system: str
    is_scs_line: bool
    needs_insulation_test: bool
    klass: str


def classify_by_cable_mark(cable_mark: str) -> Classification:
    mark = (cable_mark or "").lower()

    if any(x in mark for x in ("ввг", "кг", "nym")):
        return Classification("Электроснабжение", False, True, "electrical")

    if any(x in mark for x in ("fo", "opt", "опт", "9/125", "50/125", "дптс", "ов", "7кн")):
        return Classification("СВН", False, False, "optical")

    if any(x in mark for x in ("utp", "ftp", "stp", "cat", "pvcls")):
        return Classification("СКС", True, False, "copper")

    return Classification("СКС", True, False, "copper")


@dataclass(frozen=True)
class ResolvedSheetSchema:
    trace_id: str
    start: str
    end: str
    mark: str
    spec: str
    length: str


_COLUMN_ALIASES = {
    "trace_id": (
        "Обознач. кабеля, провода",
        "Обозначение кабеля, провода",
        "Обозначение кабеля",
        "Обознач. кабеля",
        "Обозначение",
        "Наименование и номер кабеля по кабельному журналу или исполнительной схеме",
        "Трасса",
    ),
    "start": ("Начало", "Откуда", "Начальная точка"),
    "end": ("Конец", "Куда", "Конечная точка"),
    "mark": ("Марка", "Кабель, провод", "Кабель", "Марка кабеля"),
    "spec": ("Кол., число и сечение жил", "Кол. число и сечение жил", "Спецификация", "Тип/Марка"),
    "length": ("Длина, м", "Длина", "Протяженность, м", "Длинам"),
}


def resolve_sheet_schema(columns: List[str]) -> Optional[ResolvedSheetSchema]:
    normalized_to_original = {normalize_header(col): col for col in columns if normalize_text(col)}
    resolved: dict[str, str] = {}

    for logical_name, aliases in _COLUMN_ALIASES.items():
        for alias in aliases:
            match = normalized_to_original.get(normalize_header(alias))
            if match:
                resolved[logical_name] = match
                break

    required = {"trace_id", "start", "end", "mark", "length"}
    if not required.issubset(resolved):
        return None

    resolved.setdefault("spec", "")
    return ResolvedSheetSchema(
        trace_id=resolved["trace_id"],
        start=resolved["start"],
        end=resolved["end"],
        mark=resolved["mark"],
        spec=resolved["spec"],
        length=resolved["length"],
    )


def build_cable_tables(df: pd.DataFrame, schema: ResolvedSheetSchema) -> Dict[str, Any]:
    cable_sections: List[Dict[str, Any]] = []
    cable_journal: List[Dict[str, Any]] = []
    totals = {
        "scs_lines": 0,
        "insulation_sections": 0,
        "link_lines": 0,
        "video_coax_lines": 0,
        "optical_lines": 0,
    }

    idx = 1
    for _, row in df.iterrows():
        trace_id = normalize_text(row.get(schema.trace_id))
        start = normalize_text(row.get(schema.start))
        end = normalize_text(row.get(schema.end))
        mark = normalize_text(row.get(schema.mark))
        spec = normalize_text(row.get(schema.spec)) if schema.spec else ""
        cable_mark = join_non_empty([mark, spec], sep=" ")
        length_m = to_optional_float(row.get(schema.length))

        if not trace_id and not cable_mark and length_m is None and not start and not end:
            continue
        if not cable_mark or length_m is None:
            continue

        endpoints = f"{start} — {end}".strip(" —")
        pairs_or_cores = parse_pairs_or_cores(cable_mark)
        cls = classify_by_cable_mark(cable_mark)

        if cls.klass == "electrical":
            totals["insulation_sections"] += 1
        elif cls.klass == "optical":
            totals["optical_lines"] += 1
        elif cls.klass == "copper":
            totals["scs_lines"] += 1

        cable_journal.append({
            "trace_id": trace_id,
            "start_point": start,
            "end_point": end,
            "cable_mark": cable_mark,
            "length_m": float(length_m),
            "cable_type": cable_mark,
            "pairs_or_cores": int(pairs_or_cores),
            "notes": "",
        })

        cable_sections.append({
            "id": idx,
            "trace_id": trace_id,
            "system": cls.system,
            "cable_type": cable_mark,
            "length_m": float(length_m),
            "pairs_or_cores": int(pairs_or_cores),
            "endpoints": endpoints,
            "is_scs_line": bool(cls.is_scs_line),
            "needs_insulation_test": bool(cls.needs_insulation_test),
            "rationale": "auto: by cable mark",
        })
        idx += 1

    return {"totals": totals, "cable_sections": cable_sections, "cable_journal": cable_journal}


def build_result_json(cable_payload: Dict[str, Any], *, project_code: str) -> Dict[str, Any]:
    payload = build_empty_cable_payload()
    payload["project"] = {"project_code": project_code, "project_title": project_code}
    payload["summaries"]["cable_sections_totals"] = cable_payload["totals"]
    payload["tables"]["cable_sections"] = cable_payload["cable_sections"]
    payload["tables"]["cable_journal"] = cable_payload["cable_journal"]
    return payload


def try_build_cable_json_from_excel(
    excel_path: Path,
    *,
    project_code: Optional[str] = None,
    selected_sheets: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    try:
        workbook = pd.read_excel(excel_path, sheet_name=None)
    except Exception as exc:
        logger.warning(f"Не удалось прочитать Excel кабелей {excel_path.name}: {exc}")
        return None

    selected = {name.casefold() for name in selected_sheets or []}

    for sheet_name, df in workbook.items():
        if selected and sheet_name.casefold() not in selected:
            continue
        df.columns = [normalize_text(c) for c in df.columns]
        schema = resolve_sheet_schema(df.columns.tolist())
        if not schema:
            continue

        cable_payload = build_cable_tables(df, schema)
        if not cable_payload["cable_journal"]:
            logger.info(f"Лист {sheet_name} похож на кабельный, но полезных строк не найдено.")
            continue

        logger.info(f"Кабельный журнал разобран детерминированно: лист '{sheet_name}', строк={len(cable_payload['cable_journal'])}")
        return build_result_json(cable_payload, project_code=project_code or excel_path.stem)

    return None

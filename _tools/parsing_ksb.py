from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd


EXCEL_PATH = Path(r"c:\Users\n.kudrya\Documents\temp\2\cable\12014-81-1400-КСБ1.pdf.xlsx")

# -------------------- utils --------------------

def normalize_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, float) and pd.isna(v):
        return ""
    s = str(v).strip()
    return "" if s.lower() == "nan" else s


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


_PAIRS_OR_CORES_RE = re.compile(r"(\d+)\s*x", re.IGNORECASE)
_ANY_NUMBER_RE = re.compile(r"(\d+)")


def parse_pairs_or_cores(cable_mark: str) -> int:
    if not isinstance(cable_mark, str) or not cable_mark.strip():
        return 1
    s = cable_mark.lower().replace("х", "x")
    m = _PAIRS_OR_CORES_RE.search(s)
    if m:
        return int(m.group(1))
    m = _ANY_NUMBER_RE.search(s)
    if m:
        return int(m.group(1))
    return 1


@dataclass(frozen=True)
class Classification:
    system: str
    is_scs_line: bool
    needs_insulation_test: bool
    klass: str  # electrical|copper|optical


def classify_by_cable_mark(cable_mark: str) -> Classification:
    """
    Т.к. в новой Excel нет 'system_text', классифицируем по марке кабеля.
    Правила можно расширять.
    """
    mark = (cable_mark or "").lower()

    # Электрика
    if "ввг" in mark or "кг" in mark:
        return Classification(system="Электроснабжение", is_scs_line=False, needs_insulation_test=True, klass="electrical")

    # Оптика
    if "опт" in mark or "ок" in mark or "ok" in mark:
        return Classification(system="СВН", is_scs_line=False, needs_insulation_test=False, klass="optical")

    # СКС / медь (Ethernet и т.п.)
    if any(x in mark for x in ("utp", "ftp", "stp", "cat", "pvcls")):
        return Classification(system="СКС", is_scs_line=True, needs_insulation_test=False, klass="copper")

    # Default: СКС
    return Classification(system="СКС", is_scs_line=True, needs_insulation_test=False, klass="copper")


# -------------------- schema mapping --------------------

@dataclass(frozen=True)
class ExcelSchema:
    pp: str = "п/п"
    trace_id: str = "Обозначение кабеля, провода"
    start: str = "Начало"
    start_room: str = "№ Помещение начало"
    end: str = "Конец"
    end_room: str = "№ Помещение конец"
    cable_mark: str = "Кабель, провод"
    length: str = "длина"


def require_columns(df: pd.DataFrame, schema: ExcelSchema) -> None:
    required = [
        schema.pp, schema.trace_id,
        schema.start, schema.start_room,
        schema.end, schema.end_room,
        schema.cable_mark, schema.length,
    ]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise KeyError(
            "Не найдены обязательные колонки: "
            + ", ".join(missing)
            + f"\nЕсть колонки: {df.columns.tolist()}"
        )


# -------------------- builder --------------------

def build_cable_tables(df: pd.DataFrame, schema: ExcelSchema) -> Dict[str, Any]:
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
        pp = normalize_text(row.get(schema.pp))
        if not pp:
            continue

        trace_id = normalize_text(row.get(schema.trace_id))
        start = normalize_text(row.get(schema.start))
        start_room = normalize_text(row.get(schema.start_room))
        end = normalize_text(row.get(schema.end))
        end_room = normalize_text(row.get(schema.end_room))
        cable_mark = normalize_text(row.get(schema.cable_mark))
        length_m = to_optional_float(row.get(schema.length))

        if not cable_mark or length_m is None:
            continue

        start_full = ", ".join([x for x in (start, start_room) if x])
        end_full = ", ".join([x for x in (end, end_room) if x])
        endpoints = f"{start_full} — {end_full}"

        pairs_or_cores = parse_pairs_or_cores(cable_mark)
        cls = classify_by_cable_mark(cable_mark)

        # totals
        if cls.klass == "electrical":
            totals["insulation_sections"] += 1
        elif cls.klass == "optical":
            totals["optical_lines"] += 1
        elif cls.klass == "copper":
            totals["scs_lines"] += 1

        # cable_journal row (required: trace_id, start_point, end_point, cable_mark, length_m)
        cable_journal.append({
            "trace_id": trace_id,
            "start_point": start_full,
            "end_point": end_full,
            "cable_mark": cable_mark,
            "length_m": float(length_m),
            "cable_type": cable_mark,
            "pairs_or_cores": int(pairs_or_cores),
            "notes": "",
        })

        # cable_sections row (required: id, system, cable_type, length_m, pairs_or_cores, endpoints, is_scs_line, needs_insulation_test)
        cable_sections.append({
            "id": idx,
            "trace_id": trace_id,  # не обязателен по схеме, но полезен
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

    return {
        "totals": totals,
        "cable_sections": cable_sections,
        "cable_journal": cable_journal,
    }


def build_result_json(df: pd.DataFrame, cable_payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Собираем JSON, который проходит твою JSON_SCHEMA:
    - summaries.total_switch_ports обязателен -> ставим 0
    - tables требует equipment_3_1, calc_4_1, ferp_4_2, cable_sections -> даём пустые списки + кабели
    """
    return {
        "document_context": {},  # в схеме не required
        "project": {
            "project_code": "TBD",
            "project_title": "TBD",
        },
        "equipment": [],
        "summaries": {
            "total_switch_ports": 0,
            "cable_sections_totals": cable_payload["totals"],
            "notes": "",
        },
        "tables": {
            "equipment_3_1": [],
            "calc_4_1": [],
            "ferp_4_2": [],
            "cable_sections": cable_payload["cable_sections"],
            "cable_journal": cable_payload["cable_journal"],
        },
    }


def build_json_from_excel(excel_path: Path, sheet_name: int | str = 0) -> Dict[str, Any]:
    df = pd.read_excel(excel_path, sheet_name=sheet_name)
    df.columns = [normalize_text(c) for c in df.columns]

    schema = ExcelSchema()
    require_columns(df, schema)

    cable_payload = build_cable_tables(df, schema)
    return build_result_json(df, cable_payload)


def write_json(out_path: Path, payload: Dict[str, Any]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=4)


def main() -> None:
    payload = build_json_from_excel(EXCEL_PATH, sheet_name=0)
    out_path = EXCEL_PATH.parent / f"{EXCEL_PATH.stem}_cables_parsed.json"
    write_json(out_path, payload)
    print("Готово!")
    print("Файл JSON создан:", out_path)


if __name__ == "__main__":
    main()

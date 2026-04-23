from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd


EXCEL_PATH = Path(r"c:\temp\3\cables\12010-81-1000-СС2.xlsx")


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


def join_non_empty(parts: List[str], sep: str = " ") -> str:
    return sep.join([p for p in parts if p]).strip()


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
    mark = (cable_mark or "").lower()

    # Электрика
    if any(x in mark for x in ("ввг", "кг")):
        return Classification(
            system="Электроснабжение",
            is_scs_line=False,
            needs_insulation_test=True,
            klass="electrical",
        )

    # Оптика
    if any(x in mark for x in (
        "fo",        # Fiber Optic
        "opt",       # optical
        "опт",
        "9/125",     # одномод
        "50/125",    # многомод (на будущее)
        "ДПТс - нг",
        "8 ОВ",
        "7кН"
    )):
        return Classification(
            system="СВН",
            is_scs_line=False,
            needs_insulation_test=False,
            klass="optical",
        )

    # СКС / медь
    if any(x in mark for x in ("utp", "ftp", "stp", "cat", "pvcls")):
        return Classification(
            system="СКС",
            is_scs_line=True,
            needs_insulation_test=False,
            klass="copper",
        )

    # Default
    return Classification(
        system="СКС",
        is_scs_line=True,
        needs_insulation_test=False,
        klass="copper",
    )


# -------------------- schema mapping --------------------

@dataclass(frozen=True)
class ExcelSchema:
    trace_id: str = "Обознач. кабеля, провода"
    start: str = "Начало"
    end: str = "Конец"
    notes: str = "Участок трассы кабеля, провода"
    mark: str = "Марка"
    spec: str = "Кол., число и сечение жил"
    length: str = "Длина, м"


def require_columns(df: pd.DataFrame, schema: ExcelSchema) -> None:
    required = [schema.trace_id, schema.start, schema.end, schema.mark, schema.spec, schema.length]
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
        trace_id = normalize_text(row.get(schema.trace_id))
        start = normalize_text(row.get(schema.start))
        end = normalize_text(row.get(schema.end))

        mark = normalize_text(row.get(schema.mark))
        spec = normalize_text(row.get(schema.spec))
        cable_mark = join_non_empty([mark, spec], sep=" ")

        length_m = to_optional_float(row.get(schema.length))

        # пропускаем пустые/неполные строки
        if not trace_id and not cable_mark and length_m is None and not start and not end:
            continue

        if not cable_mark or length_m is None:
            continue

        endpoints = f"{start} — {end}".strip(" —")

        pairs_or_cores = parse_pairs_or_cores(cable_mark)
        cls = classify_by_cable_mark(cable_mark)

        # totals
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


def build_result_json(cable_payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Минимально валидный объект под твою JSON_SCHEMA,
    заполняем только нужное по кабелям + обязательные пустышки.
    """
    return {
        "document_context": {},
        "project": {"project_code": "TBD", "project_title": "TBD"},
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
    return build_result_json(cable_payload)


def write_json(out_path: Path, payload: Dict[str, Any]) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=4)


def main() -> None:
    payload = build_json_from_excel(EXCEL_PATH, sheet_name=0)

    out_dir = Path(r"c:\temp\2\Output")
    out_dir.mkdir(parents=True, exist_ok=True)

    out_path = out_dir / "cables_parsed.json"

    write_json(out_path, payload)

    print("Готово!")
    print("Файл JSON создан:", out_path)



if __name__ == "__main__":
    main()

import pandas as pd
import json
import re
from pathlib import Path


EXCEL_PATH = Path(r"c:\temp\2\Output\2023-02-01-КСБ\cable.xlsx")


def to_float(x):
    if isinstance(x, (int, float)):
        return float(x)
    if isinstance(x, str):
        x = x.replace(",", ".").strip()
        try:
            return float(x)
        except:
            return None
    return None


def parse_pairs_or_cores(spec: str):
    if not isinstance(spec, str):
        return 1
    s = spec.lower().replace("х", "x")
    m = re.search(r"(\d+)\s*x", s)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)", s)
    if m:
        return int(m.group(1))
    return 1


def classify_line(system_text: str, cable_mark: str):
    sys = (system_text or "").lower()
    mark = (cable_mark or "").lower()

    if "ввг" in mark or "элект" in sys:
        return ("Электроснабжение", False, True, "electrical")

    if "скуд" in sys or "ap" in sys:
        return ("СКУД", True, False, "copper")

    if "utp" in mark or "cat" in mark:
        return ("СКС", True, False, "copper")

    if "опт" in mark:
        return ("СВН", False, False, "optical")

    return ("СКС", True, False, "copper")


def build_json():
    df = pd.read_excel(EXCEL_PATH)

    # В файле 9 колонок → удаляем одну лишнюю ("хар-ка")
    df = df.iloc[:, [0, 1, 3, 4, 5, 6, 7, 8]]

    df.columns = [
        "trace_id",        # Обозначение
        "cable_mark",      # Заводская марка
        "dir_from",        # начало
        "dir_to",          # конец
        "length",          # длина
        "system_text",     # система
        "building",        # здание
        "access_point"     # точка доступа
    ]

    cable_sections = []
    cable_journal = []

    totals = {
        "scs_lines": 0,
        "insulation_sections": 0,
        "link_lines": 0,
        "video_coax_lines": 0,
        "optical_lines": 0
    }

    idx = 1

    for _, row in df.iterrows():
        trace_id = str(row["trace_id"]).strip()
        cable_mark = str(row["cable_mark"]).strip()
        start = str(row["dir_from"]).strip()
        end = str(row["dir_to"]).strip()
        system_text = str(row["system_text"]).strip()
        length = to_float(row["length"])

        if length is None:
            continue

        pairs = parse_pairs_or_cores(cable_mark)

        system, is_scs_line, needs_insulation_test, klass = classify_line(system_text, cable_mark)

        # totals update
        if klass == "electrical":
            totals["insulation_sections"] += 1
        elif klass == "optical":
            totals["optical_lines"] += 1
        elif klass == "copper":
            totals["scs_lines"] += 1

        # cable_journal entry
        cable_journal.append({
            "trace_id": trace_id,
            "start_point": start,
            "end_point": end,
            "cable_mark": cable_mark,
            "length_m": length,
            "cable_type": cable_mark,
            "pairs_or_cores": pairs,
            "notes": f"{system_text}, {row['building']}, {row['access_point']}"
        })

        # cable_sections entry
        cable_sections.append({
            "id": idx,
            "trace_id": trace_id,
            "system": system,
            "cable_type": cable_mark,
            "length_m": length,
            "pairs_or_cores": pairs,
            "endpoints": f"{start} — {end}",
            "is_scs_line": bool(is_scs_line),
            "needs_insulation_test": bool(needs_insulation_test),
            "rationale": system_text
        })

        idx += 1

    result = {
        "summaries": {
            "cable_sections_totals": totals,
            "notes": ""
        },
        "tables": {
            "cable_sections": cable_sections,
            "cable_journal": cable_journal
        }
    }

    out_path = EXCEL_PATH.parent / (EXCEL_PATH.stem + "_parsed.json")

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=4)

    print("Готово!")
    print("Файл JSON создан:", out_path)


if __name__ == "__main__":
    build_json()

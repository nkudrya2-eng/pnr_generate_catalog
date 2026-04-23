"""Build a normalized equipment database from collected validated.json records."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from _tools.collect_equipment_from_validated import main as collect_raw_equipment_main


USE_RUN_SETTINGS = True
RUN_OUTPUT_DIR = Path(r"c:\temp\3\Output\_journal")
RUN_RAW_JSON = RUN_OUTPUT_DIR / "equipment_from_validated_raw.json"
RUN_DB_JSON = RUN_OUTPUT_DIR / "equipment_clean_db.json"
RUN_DB_CSV = RUN_OUTPUT_DIR / "equipment_clean_db.csv"


def normalize_spaces(value: str) -> str:
    return " ".join((value or "").split())


def normalize_text(value: str) -> str:
    return normalize_spaces(value).strip().casefold()


def normalize_vendor(value: str) -> str:
    text = normalize_text(value)
    replacements = {
        "inner range": "inner range",
        "pcb&k": "pcb&k",
        "ооо «голд линк»": "голд линк",
        'ооо "голд линк"': "голд линк",
    }
    return replacements.get(text, text)


def normalize_model(value: str) -> str:
    text = normalize_text(value)
    text = text.replace("–", "-").replace("—", "-")
    text = re.sub(r"\s+", "", text)
    return text


def normalize_name(value: str) -> str:
    text = normalize_text(value)
    text = text.replace("ё", "е")
    text = re.sub(r"[\"'“”«»]+", "", text)
    text = re.sub(r"\([^)]*\)", "", text)
    text = re.sub(r"[^0-9a-zа-я+\-./ ]+", " ", text)
    text = normalize_spaces(text)
    return text


def choose_canonical_str(values: set[str]) -> str:
    cleaned = [normalize_spaces(value) for value in values if normalize_spaces(value)]
    if not cleaned:
        return ""
    return sorted(cleaned, key=lambda item: (len(item), item.casefold()))[0]


def ensure_raw_json_exists(raw_json: Path) -> None:
    if raw_json.exists():
        return
    collect_raw_equipment_main()


def load_raw_records(raw_json: Path) -> list[dict]:
    ensure_raw_json_exists(raw_json)
    payload = json.loads(raw_json.read_text(encoding="utf-8"))
    records = payload.get("records") or []
    if not isinstance(records, list):
        raise ValueError("Raw equipment JSON has no records list")
    return [record for record in records if isinstance(record, dict)]


def make_key(record: dict) -> tuple[str, str, str]:
    equipment_type = normalize_text(str(record.get("equipment_type") or ""))
    vendor = normalize_vendor(str(record.get("vendor") or ""))
    model = normalize_model(str(record.get("model_or_code") or ""))
    name = normalize_name(str(record.get("name") or ""))
    identity = model or name
    return equipment_type, vendor, identity


def build_clean_db(records: list[dict]) -> list[dict]:
    grouped: dict[tuple[str, str, str], dict] = {}

    for record in records:
        key = make_key(record)
        entry = grouped.setdefault(
            key,
            {
                "canonical_key": "|".join(key),
                "equipment_type": key[0],
                "canonical_name": "",
                "canonical_model_or_code": "",
                "canonical_vendor": "",
                "aliases": {
                    "names": set(),
                    "models": set(),
                    "vendors": set(),
                },
                "occurrences": 0,
                "total_quantity": 0,
                "projects": set(),
                "site_titles": set(),
                "works": set(),
                "descriptions": set(),
                "ferp": set(),
                "max_priority": 0,
                "max_ki": 0,
                "max_ku": 0,
                "sources": set(),
            },
        )

        name = normalize_spaces(str(record.get("name") or ""))
        model = normalize_spaces(str(record.get("model_or_code") or ""))
        vendor = normalize_spaces(str(record.get("vendor") or ""))
        project_code = normalize_spaces(str(record.get("project_code") or ""))
        site_title = normalize_spaces(str(record.get("site_title") or ""))
        work = normalize_spaces(str(record.get("work") or ""))
        description = normalize_spaces(str(record.get("description") or ""))
        ferp = normalize_spaces(str(record.get("ferp") or ""))
        source = normalize_spaces(str(record.get("source_validated_json") or ""))

        if name:
            entry["aliases"]["names"].add(name)
        if model:
            entry["aliases"]["models"].add(model)
        if vendor:
            entry["aliases"]["vendors"].add(vendor)
        if project_code:
            entry["projects"].add(project_code)
        if site_title:
            entry["site_titles"].add(site_title)
        if work:
            entry["works"].add(work)
        if description:
            entry["descriptions"].add(description)
        if ferp:
            entry["ferp"].add(ferp)
        if source:
            entry["sources"].add(source)

        entry["occurrences"] += 1
        entry["total_quantity"] += int(record.get("quantity") or 0)
        entry["max_priority"] = max(entry["max_priority"], int(record.get("priority") or 0))
        entry["max_ki"] = max(entry["max_ki"], int(record.get("ki") or 0))
        entry["max_ku"] = max(entry["max_ku"], int(record.get("ku") or 0))

    result: list[dict] = []
    for _, entry in grouped.items():
        names = entry["aliases"]["names"]
        models = entry["aliases"]["models"]
        vendors = entry["aliases"]["vendors"]
        clean_entry = {
            "canonical_key": entry["canonical_key"],
            "equipment_type": entry["equipment_type"],
            "canonical_name": choose_canonical_str(names),
            "canonical_model_or_code": choose_canonical_str(models),
            "canonical_vendor": choose_canonical_str(vendors),
            "aliases": {
                "names": sorted(names, key=lambda item: item.casefold()),
                "models": sorted(models, key=lambda item: item.casefold()),
                "vendors": sorted(vendors, key=lambda item: item.casefold()),
            },
            "occurrences": entry["occurrences"],
            "total_quantity": entry["total_quantity"],
            "projects": sorted(entry["projects"], key=lambda item: item.casefold()),
            "site_titles": sorted(entry["site_titles"], key=lambda item: item.casefold()),
            "works": sorted(entry["works"], key=lambda item: item.casefold()),
            "descriptions": sorted(entry["descriptions"], key=lambda item: item.casefold()),
            "ferp": sorted(entry["ferp"], key=lambda item: item.casefold()),
            "max_priority": entry["max_priority"],
            "max_ki": entry["max_ki"],
            "max_ku": entry["max_ku"],
            "sources": sorted(entry["sources"], key=lambda item: item.casefold()),
        }
        result.append(clean_entry)

    return sorted(
        result,
        key=lambda item: (
            str(item["equipment_type"]).casefold(),
            str(item["canonical_name"]).casefold(),
            str(item["canonical_model_or_code"]).casefold(),
        ),
    )


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "canonical_key",
        "equipment_type",
        "canonical_name",
        "canonical_model_or_code",
        "canonical_vendor",
        "occurrences",
        "total_quantity",
        "max_priority",
        "max_ki",
        "max_ku",
        "projects_count",
        "site_titles_count",
        "aliases_names",
        "aliases_models",
        "aliases_vendors",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(
                {
                    "canonical_key": row["canonical_key"],
                    "equipment_type": row["equipment_type"],
                    "canonical_name": row["canonical_name"],
                    "canonical_model_or_code": row["canonical_model_or_code"],
                    "canonical_vendor": row["canonical_vendor"],
                    "occurrences": row["occurrences"],
                    "total_quantity": row["total_quantity"],
                    "max_priority": row["max_priority"],
                    "max_ki": row["max_ki"],
                    "max_ku": row["max_ku"],
                    "projects_count": len(row["projects"]),
                    "site_titles_count": len(row["site_titles"]),
                    "aliases_names": " | ".join(row["aliases"]["names"]),
                    "aliases_models": " | ".join(row["aliases"]["models"]),
                    "aliases_vendors": " | ".join(row["aliases"]["vendors"]),
                }
            )


def main() -> None:
    output_dir = RUN_OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    records = load_raw_records(RUN_RAW_JSON)
    clean_db = build_clean_db(records)

    RUN_DB_JSON.write_text(
        json.dumps(
            {
                "records_source": str(RUN_RAW_JSON),
                "raw_records": len(records),
                "clean_positions": len(clean_db),
                "items": clean_db,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    write_csv(RUN_DB_CSV, clean_db)

    print(f"[OK] raw records: {len(records)}")
    print(f"[OK] clean positions: {len(clean_db)}")
    print(f"[OK] clean db json: {RUN_DB_JSON}")
    print(f"[OK] clean db csv: {RUN_DB_CSV}")


if __name__ == "__main__":
    main()

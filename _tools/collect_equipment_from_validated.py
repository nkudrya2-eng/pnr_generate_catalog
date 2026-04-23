"""Collect equipment data from all validated.json files on drive C."""
from __future__ import annotations

import csv
import importlib.util
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from extractor.json_utils import JsonFinder
except Exception:
    json_utils_path = PROJECT_ROOT / "extractor" / "json_utils.py"
    spec = importlib.util.spec_from_file_location("local_extractor_json_utils", json_utils_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Не удалось загрузить локальный модуль: {json_utils_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    JsonFinder = module.JsonFinder


USE_RUN_SETTINGS = True
RUN_SEARCH_ROOT = Path(r"C:\\")
RUN_FILENAME = "validated.json"
RUN_OUTPUT_DIR = Path(r"c:\temp\3\Output\_journal")
RUN_OUTPUT_RAW_JSON = RUN_OUTPUT_DIR / "equipment_from_validated_raw.json"
RUN_OUTPUT_SUMMARY_JSON = RUN_OUTPUT_DIR / "equipment_from_validated_summary.json"
RUN_OUTPUT_CSV = RUN_OUTPUT_DIR / "equipment_from_validated.csv"

SKIP_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "appdata",
    ".git",
    ".idea",
    "__pycache__",
    "node_modules",
    "venv",
    ".venv",
}


def load_json_robust(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8", errors="ignore")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        extracted = JsonFinder.extract_first_json(raw)
        if not extracted:
            raise
        data = json.loads(extracted)
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not contain a JSON object")
    return data


def should_skip_dir(path: Path) -> bool:
    return path.name.casefold() in SKIP_DIR_NAMES


def iter_validated_files(root: Path, filename: str):
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            for entry in current.iterdir():
                if entry.is_dir():
                    if not should_skip_dir(entry):
                        stack.append(entry)
                elif entry.is_file() and entry.name.casefold() == filename.casefold():
                    yield entry
        except (PermissionError, OSError):
            continue


def normalize_equipment_record(source_path: Path, validated_data: dict, item: dict) -> dict:
    project = validated_data.get("project") or {}
    document_context = validated_data.get("document_context") or {}
    ferp = item.get("ferp")
    if isinstance(ferp, list):
        ferp_json = json.dumps(ferp, ensure_ascii=False)
    else:
        ferp_json = ""

    return {
        "source_validated_json": str(source_path),
        "source_project_folder": source_path.parent.name,
        "project_code": str(project.get("project_code") or "").strip(),
        "project_title": str(project.get("project_title") or "").strip(),
        "site_title": str(project.get("site_title") or "").strip(),
        "category": str(project.get("category") or "").strip(),
        "system_name_nom": str(document_context.get("system_name_nom") or "").strip(),
        "system_name_rod": str(document_context.get("system_name_rod") or "").strip(),
        "equipment_type": str(item.get("equipment_type") or "").strip(),
        "name": str(item.get("name") or "").strip(),
        "model_or_code": str(item.get("model_or_code") or "").strip(),
        "vendor": str(item.get("vendor") or "").strip(),
        "description": str(item.get("description") or "").strip(),
        "quantity": item.get("quantity") or 0,
        "priority": item.get("priority") or 0,
        "work": str(item.get("work") or "").strip(),
        "ki": item.get("ki") or 0,
        "ku": item.get("ku") or 0,
        "ferp": ferp_json,
    }


def build_summary(records: list[dict]) -> list[dict]:
    grouped: dict[tuple[str, str, str, str], dict] = {}
    for record in records:
        key = (
            str(record.get("equipment_type") or ""),
            str(record.get("name") or ""),
            str(record.get("model_or_code") or ""),
            str(record.get("vendor") or ""),
        )
        summary = grouped.setdefault(
            key,
            {
                "equipment_type": key[0],
                "name": key[1],
                "model_or_code": key[2],
                "vendor": key[3],
                "occurrences": 0,
                "total_quantity": 0,
                "projects": [],
                "site_titles": [],
                "sample_work": str(record.get("work") or ""),
                "sample_description": str(record.get("description") or ""),
                "max_priority": 0,
                "max_ki": 0,
                "max_ku": 0,
            },
        )
        summary["occurrences"] += 1
        summary["total_quantity"] += int(record.get("quantity") or 0)
        summary["max_priority"] = max(summary["max_priority"], int(record.get("priority") or 0))
        summary["max_ki"] = max(summary["max_ki"], int(record.get("ki") or 0))
        summary["max_ku"] = max(summary["max_ku"], int(record.get("ku") or 0))

        project_code = str(record.get("project_code") or "")
        site_title = str(record.get("site_title") or "")
        if project_code and project_code not in summary["projects"]:
            summary["projects"].append(project_code)
        if site_title and site_title not in summary["site_titles"]:
            summary["site_titles"].append(site_title)

    return sorted(
        grouped.values(),
        key=lambda row: (
            row["equipment_type"].casefold(),
            row["name"].casefold(),
            row["model_or_code"].casefold(),
        ),
    )


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "source_validated_json",
        "source_project_folder",
        "project_code",
        "project_title",
        "site_title",
        "category",
        "system_name_nom",
        "system_name_rod",
        "equipment_type",
        "name",
        "model_or_code",
        "vendor",
        "description",
        "quantity",
        "priority",
        "work",
        "ki",
        "ku",
        "ferp",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    search_root = RUN_SEARCH_ROOT
    output_dir = RUN_OUTPUT_DIR
    output_dir.mkdir(parents=True, exist_ok=True)

    validated_files = list(iter_validated_files(search_root, RUN_FILENAME))
    records: list[dict] = []
    skipped: list[dict] = []

    for validated_path in validated_files:
        try:
            data = load_json_robust(validated_path)
            equipment = data.get("equipment") or []
            if not isinstance(equipment, list):
                skipped.append({"path": str(validated_path), "reason": "equipment is not a list"})
                continue
            for item in equipment:
                if isinstance(item, dict):
                    records.append(normalize_equipment_record(validated_path, data, item))
        except Exception as exc:
            skipped.append({"path": str(validated_path), "reason": str(exc)})

    summary = build_summary(records)

    RUN_OUTPUT_RAW_JSON.write_text(
        json.dumps(
            {
                "search_root": str(search_root),
                "validated_files_found": len(validated_files),
                "equipment_records": len(records),
                "records": records,
                "skipped_files": skipped,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    RUN_OUTPUT_SUMMARY_JSON.write_text(
        json.dumps(
            {
                "unique_equipment": len(summary),
                "summary": summary,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    write_csv(RUN_OUTPUT_CSV, records)

    print(f"[OK] validated.json найдено: {len(validated_files)}")
    print(f"[OK] записей оборудования: {len(records)}")
    print(f"[OK] уникальных позиций: {len(summary)}")
    print(f"[OK] raw json: {RUN_OUTPUT_RAW_JSON}")
    print(f"[OK] summary json: {RUN_OUTPUT_SUMMARY_JSON}")
    print(f"[OK] csv: {RUN_OUTPUT_CSV}")


if __name__ == "__main__":
    main()

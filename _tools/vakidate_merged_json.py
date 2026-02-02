import json
import os
from jsonschema import validate, ValidationError
from schema import JSON_SCHEMA


def load_json(path: str):
    """Загружает JSON-файл."""
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data) -> None:
    """Сохраняет JSON в файл с форматированием."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


def calculate_totals(cable_sections):
    """
    Автоматический подсчёт итогов по cable_sections,
    если парсер их не выдал.
    """
    totals = {
        "scs_lines": 0,
        "insulation_sections": 0,
        "link_lines": 0,
        "video_coax_lines": 0,
        "optical_lines": 0,
    }

    for section in cable_sections:
        system = (section.get("system") or "").lower()

        # Линии СКС
        if system.startswith("scs") or system.startswith("скс") or section.get("is_scs_line"):
            totals["scs_lines"] += 1

        # Изоляция
        if section.get("needs_insulation_test"):
            totals["insulation_sections"] += 1

        # Связь / линки
        if "связь" in system or "link" in system:
            totals["link_lines"] += 1

        # Коаксиал
        if "коакс" in system or "coax" in system:
            totals["video_coax_lines"] += 1

        # Оптика
        if "опт" in system or "оптика" in system or "opt" in system:
            totals["optical_lines"] += 1

    return totals


def ensure_required_tables(valid_tables: dict, original_tables: dict):
    """
    Гарантирует наличие обязательных по схеме таблиц.
    Если отсутствуют — создаёт пустые массивы.
    Если были в validated.json — сохраняет их.
    """

    required = ["equipment_3_1", "calc_4_1", "ferp_4_2"]

    for table in required:
        if table not in valid_tables:
            # Берём из оригинального validated.json, если там было
            valid_tables[table] = original_tables.get(table, [])


def merge_files(validated_path: str, cables_path: str, *, do_validate: bool = False) -> str:
    validated = load_json(validated_path)
    cables = load_json(cables_path)

    cable_tables = cables.get("tables", {})
    cable_sections = cable_tables.get("cable_sections", [])
    cable_journal = cable_tables.get("cable_journal", [])

    validated.setdefault("tables", {})
    v_tables = validated["tables"]

    # Важно: original_tables нужно снять ДО модификации
    original_tables = dict(v_tables)

    v_tables["cable_sections"] = cable_sections
    v_tables["cable_journal"] = cable_journal
    ensure_required_tables(v_tables, original_tables)

    validated.setdefault("summaries", {})
    v_summaries = validated["summaries"]

    cable_summaries = cables.get("summaries", {})
    totals = cable_summaries.get("cable_sections_totals") or calculate_totals(cable_sections)

    for key in ["scs_lines", "insulation_sections", "link_lines", "video_coax_lines", "optical_lines"]:
        totals.setdefault(key, 0)

    v_summaries["cable_sections_totals"] = totals
    v_summaries["notes"] = cable_summaries.get("notes", v_summaries.get("notes", "")) or ""

    # --- ВСЕГДА сохраняем merged ---
    out_dir = os.path.dirname(validated_path)
    out_path = os.path.join(out_dir, "validated_merged.json")
    save_json(out_path, validated)

    # --- validate опционально, без raise ---
    if do_validate:
        try:
            validate(instance=validated, schema=JSON_SCHEMA)
            print("JSON успешно прошёл валидацию.")
        except ValidationError as e:
            print("ОШИБКА СХЕМЫ (но пайплайн не остановлен):")
            print(e)
            debug_path = os.path.join(out_dir, "validated_merged_invalid.json")
            save_json(debug_path, validated)
            print(f"Невалидный JSON сохранён в {debug_path}")

    print(f"Готово! Файл сохранён: {out_path}")
    return out_path



if __name__ == "__main__":
    # ПРАВИЛЬНОЕ соответствие файлов:
    validated_path = r"c:\temp\2\Output\2023-02-01-КСБ\validated.json"
    cables_path = r"c:\temp\2\Output\2023-02-01-КСБ\cable_parsed.json"

    merge_files(validated_path, cables_path)

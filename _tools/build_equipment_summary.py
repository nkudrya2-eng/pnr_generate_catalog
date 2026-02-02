import json
import os
from pathlib import Path
import pandas as pd


def load_json_safe(path: Path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def extract_equipment_from_json(data: dict, object_name: str):
    """Извлекаем оборудование в унифицированный формат."""
    result = []

    # Таблица equipment_3_1 — главное оборудование для ПНР
    equipment_3_1 = (data.get("tables", {}) or {}).get("equipment_3_1") or []
    for item in equipment_3_1:
        result.append({
            "object": object_name,
            "section": "equipment_3_1",
            "name": item.get("name", ""),
            "model": item.get("model", ""),
            "qty": item.get("qty", ""),
            "comment": item.get("comment", "")
        })

    # “корневое” equipment (если используется)
    root_equipment = data.get("equipment") or []
    for item in root_equipment:
        result.append({
            "object": object_name,
            "section": "equipment",
            "name": item.get("name", ""),
            "model": item.get("model", ""),
            "qty": item.get("qty", ""),
            "comment": item.get("comment", "")
        })

    # Можно добавить другие таблицы (4.1, кабели и т.п.)
    # Просто размножить блок выше

    return result


def main():
    base = Path(r"c:/temp/2/Output")
    if not base.exists():
        print("Папка Output не найдена.")
        return

    rows = []

    # Идём по всем вложенным папкам
    for object_dir in base.iterdir():
        if not object_dir.is_dir():
            continue

        json_path = object_dir / "validated_merged.json"
        if not json_path.exists():
            continue

        data = load_json_safe(json_path)
        if not data:
            print(f"[WARN] JSON повреждён: {json_path}")
            continue

        equipment_rows = extract_equipment_from_json(data, object_dir.name)
        rows.extend(equipment_rows)

    if not rows:
        print("Не найдено данных оборудования.")
        return

    df = pd.DataFrame(rows)

    out_excel = Path("equipment_summary.xlsx")
    df.to_excel(out_excel, index=False)

    print(f"[OK] Таблица оборудования создана → {out_excel.resolve()}")


if __name__ == "__main__":
    main()

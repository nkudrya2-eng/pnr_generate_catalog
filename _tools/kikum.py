import os
import json

BASE_PATH = r"c:\temp\3\Output"

def process_file(filepath):
    total_ki = 0
    total_ku = 0

    with open(filepath, "r", encoding="utf-8") as f:
        data = json.load(f)

    # --- Оборудование ---
    items = data.get("equipment", [])
    for item in items:
        attrs = item.get("attributes", {})
        total_ki += int(attrs.get("ki", 0) or 0)
        total_ku += int(attrs.get("ku", 0) or 0)

    # --- Создаём структуру summaries при необходимости ---
    if "summaries" not in data:
        data["summaries"] = {}

    if "channel_totals" not in data["summaries"]:
        data["summaries"]["channel_totals"] = {}

    # --- Записываем новые значения ---
    data["summaries"]["channel_totals"]["ki"] = total_ki
    data["summaries"]["channel_totals"]["ku"] = total_ku
    data["summaries"]["channel_totals"]["total"] = total_ki + total_ku

    # --- Сохраняем файл ---
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

    print("=" * 60)
    print(f"Файл обновлён: {filepath}")
    print(f"Новые значения: ki={total_ki}, ku={total_ku}, total={total_ki + total_ku}")


for root, dirs, files in os.walk(BASE_PATH):
    for file in files:
        if file == "validated_merged.json":
            full_path = os.path.join(root, file)
            process_file(full_path)
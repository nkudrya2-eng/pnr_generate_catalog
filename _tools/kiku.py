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
        total_ki += attrs.get("ki", 0)
        total_ku += attrs.get("ku", 0)

    # --- Summary ---
    summaries = data.get("summaries", {})
    channel_totals = summaries.get("channel_totals", {})

    summary_ki = channel_totals.get("ki", 0)
    summary_ku = channel_totals.get("ku", 0)

    print("=" * 60)
    print(f"Файл: {filepath}")
    print(f"Фактически:   ki={total_ki}, ku={total_ku}")
    print(f"В summaries:  ki={summary_ki}, ku={summary_ku}")
    print(f"ki совпадает: {total_ki == summary_ki}")
    print(f"ku совпадает: {total_ku == summary_ku}")


for root, dirs, files in os.walk(BASE_PATH):
    for file in files:
        if file == "validated_merged.json":
            full_path = os.path.join(root, file)
            process_file(full_path)
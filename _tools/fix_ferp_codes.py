import json
import re
from pathlib import Path

# Паттерн правильного ФЕРп-кода
FERP_PATTERN = re.compile(r"(ФЕРп\s*\d{2}-\d{2}-\d{3}-\d{2})")

BASE_DIR = Path(r"c:/temp/2/Output")  # при необходимости обнови


def fix_ferp_code(raw: str) -> str:
    """
    Исправляет искажённые, склеенные и неполные коды ФЕРп.
    Возвращает корректный код, если возможно.
    """

    if not raw or not isinstance(raw, str):
        return raw

    # 1. Если уже валидный — возвращаем
    if FERP_PATTERN.fullmatch(raw.strip()):
        return raw.strip()

    # 2. Ищем любые вхождения корректных кодов внутри строки
    matches = FERP_PATTERN.findall(raw)
    if matches:
        return matches[0].strip()

    # 3. Восстановление из чисел (очень частая проблема)
    digits = re.findall(r"\d+", raw)

    if len(digits) >= 4:
        NN, PP, XXX, YY = digits[:4]
        XXX = XXX.zfill(3)
        YY = YY.zfill(2)
        return f"ФЕРп {NN}-{PP}-{XXX}-{YY}"

    # 4. Если ничего нельзя сделать — возвращаем как есть
    return raw.strip()


def process_json(path: Path):
    """
    Обработать один конкретный validated.json
    """
    print(f"\n=== Обработка {path} ===")

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        print(f"[ERR] Не удалось загрузить JSON: {e}")
        return

    changed = False

    # --- equipment[].ferp[] ---
    for eq in data.get("equipment", []):
        for ferp in eq.get("ferp", []):
            old = ferp.get("code")
            new = fix_ferp_code(old)
            if old != new:
                print(f"[FIX] equipment: '{old}' → '{new}'")
                ferp["code"] = new
                changed = True

    # --- tables.ferp_4_2[] ---
    tables = data.get("tables", {})
    for ferp in tables.get("ferp_4_2", []):
        old = ferp.get("code")
        new = fix_ferp_code(old)
        if old != new:
            print(f"[FIX] tables.ferp_4_2: '{old}' → '{new}'")
            ferp["code"] = new
            changed = True

    if changed:
        # Красиво перезаписываем JSON
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
        print("[OK] Изменения сохранены.")
    else:
        print("[OK] Исправлений не требуется.")


def main():
    """
    Проход по всем Output/<object>/validated.json
    """
    if not BASE_DIR.exists():
        print(f"[ERR] Директория не найдена: {BASE_DIR}")
        return

    for obj_dir in BASE_DIR.iterdir():
        if not obj_dir.is_dir():
            continue

        json_path = obj_dir / "validated.json"
        if json_path.exists():
            process_json(json_path)


if __name__ == "__main__":
    main()

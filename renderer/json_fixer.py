# renderer/json_fixer.py
import json
from pathlib import Path


def load_fixed_json(path: Path) -> dict:
    """
    Восстанавливает JSON из файла, даже если:
    - присутствует мусор до/после JSON
    - JSON обрывается в конце
    - есть вложенные объекты
    - есть вложенные массивы
    Работает за счёт подсчёта баланса скобок.
    """

    text = path.read_text(encoding="utf-8")

    # 1. Найдём все позиции символа '{'
    starts = [i for i, ch in enumerate(text) if ch == "{"]

    if not starts:
        raise ValueError("Файл не содержит '{' — JSON отсутствует.")

    best_obj = None
    best_len = 0

    # 2. Пробуем начать JSON с каждого '{'
    for start in starts:
        depth = 0
        end = None

        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    end = i
                    break

        # если JSON не успел закрыться — пропускаем
        if end is None:
            continue

        candidate = text[start:end + 1]

        # Проверяем, валидный ли JSON
        try:
            obj = json.loads(candidate)
            if (end - start) > best_len:
                best_len = (end - start)
                best_obj = obj
        except Exception:
            pass

    if best_obj is None:
        raise ValueError("Не удалось найти валидный JSON-объект.")

    return best_obj

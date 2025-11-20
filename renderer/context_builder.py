from typing import Dict, Any


def build_context(data: Dict[str, Any]) -> Dict[str, Any]:
    ctx: Dict[str, Any] = {}

    # Защита от None (если прилетел null из JSON)
    project_data = data.get("project") or {}
    doc_context = data.get("document_context") or {}
    summaries_data = data.get("summaries") or {}
    tables = data.get("tables") or {}

    # === 1. Добавляем структурированные объекты (доступ через точку) ===
    # Пример в шаблоне: {{ project.code }}
    ctx["project"] = project_data
    ctx["document_context"] = doc_context
    ctx["summaries"] = summaries_data
    ctx["tables"] = tables

    # === 2. Добавляем flatten-ключи с префиксами (САМЫЙ НАДЕЖНЫЙ СПОСОБ) ===
    # Пример: {{ project_code }}, {{ summaries_total_cost }}
    def flatten(prefix: str, obj: Dict[str, Any]):
        for k, v in obj.items():
            # Формируем ключ: если есть префикс -> prefix_key, иначе -> key
            key = f"{prefix}_{k}" if prefix else k

            if isinstance(v, dict):
                flatten(key, v)
            else:
                ctx[key] = v

    # Важен порядок вызовов для ключей без префиксов (если они пересекаются)
    flatten("", doc_context)  # {{ developer_name }}
    flatten("project", project_data)  # {{ project_code }} (если внутри code)
    flatten("summaries", summaries_data)

    # === 3. Добавляем "короткие" ключи (Осторожно с перезаписью!) ===
    # Если вы хотите использовать {{ code }} вместо {{ project_code }}
    # Лучше делать это явно для конкретных полей, чтобы избежать коллизий.

    # Приоритет: project перезапишет document_context (если так задумано)
    for k, v in doc_context.items():
        if not isinstance(v, dict):  # Не копируем вложенные словари в корень
            ctx[k] = v

    for k, v in project_data.items():
        if not isinstance(v, dict):
            ctx[k] = v

    # === 4. Derived values (Вычисляемые поля) ===
    equipment = data.get("equipment") or []  # защита от None

    ctx["equipment_count"] = len(equipment)
    ctx["equipment_3_1_count"] = len(tables.get("equipment_3_1") or [])
    ctx["calc_4_1_count"] = len(tables.get("calc_4_1") or [])
    ctx["ferp_4_2_count"] = len(tables.get("ferp_4_2") or [])
    ctx["cable_sections_count"] = len(tables.get("cable_sections") or [])

    # === ОТЛАДКА ===
    # Раскомментируйте строку ниже, чтобы увидеть все доступные ключи в консоли
    # print("KEYS:", list(ctx.keys()))
    #print(list(ctx.keys()))
    return ctx
# PNR Generator (Gemini)

Кратко: инструмент извлекает текст из XLSX, просит LLM вернуть JSON по схеме, валидирует/нормализует его и рендерит ПНР (DOCX/PDF) по шаблонам.

## Поток обработки
1. `extractor/excel.py` читает XLSX и собирает текст по листам.
2. `prompt/builder.py` собирает промпт на основе шаблона и JSON-схемы.
3. LLM возвращает JSON (валидируется и сохраняется как `validated.json`).
4. При наличии `cables_parsed.json` выполняется merge в `validated_merged.json`, а `validated.json` перезаписывается слитой версией.
5. `renderer/render_pnr.py` формирует DOCX/PDF по шаблонам.

## Требования
- Python 3.10+
- Зависимости проекта (основные): `openpyxl`, `loguru`, `docxtpl`, `python-docx`, `jsonschema`.

## Конфигурация
- `config.py` — основная конфигурация пайплайна (пути, модель/провайдер LLM, таймеры).
- `renderer/config.py` — пути к шаблонам DOCX (ПНР/ПМИ).

Важно:
- В `config.py` сейчас зашиты ключи. Рекомендуется вынести их в переменные окружения/`.env` и не коммитить секреты.
- Базовый путь по умолчанию: `c:/temp/2`. Измени `base_dir` при необходимости.

## Запуск
- Положи входные XLSX в папку `base_dir` (по умолчанию `c:/temp/2`).
- Запусти:

```powershell
python main.py
```

## Выходные артефакты
Для каждого XLSX создаётся папка `Output/<имя_файла>/` с файлами:
- `full_text.txt` / `full_text.json` — извлечённый текст.
- `used_prompt.txt` — промпт, отправленный в LLM.
- `validated.json` — итоговый JSON по схеме (валидный, pretty-printed).
- `validated_merged.json` — JSON после слияния `cables_parsed.json` (если он есть).
- `raw_response.txt` / `*.error.txt` — диагностика при ошибках.
- `<имя>-ПНР.docx`, `<имя>-ПНР.pdf` — рендер ПНР.
- `<имя>-ПМИ.docx` — рендер ПМИ (если задан шаблон).

## Структура проекта (кратко)
- `main.py` — основной вход и пайплайн.
- `extractor/` — извлечение текста из XLSX и поиск JSON в ответе LLM.
- `llm/` — клиенты LLM и фабрика.
- `prompt/` — сборка промпта.
- `renderer/` — рендер DOCX/PDF по JSON.
- `_tools/` — утилиты для merge/валидации JSON.
- `processor.py` — legacy-пайплайн (не используется в `main.py`, оставлен для справки).

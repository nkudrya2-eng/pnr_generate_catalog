# PNR Generator Gemini

Проект автоматизирует подготовку ПНР-документации из `PDF`, `XLSX` и входных `JSON`.

Основной рабочий сценарий сейчас завязан на [`run_auto_pipeline.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/run_auto_pipeline.py), который:

1. Читает исходный файл.
2. Пытается выделить спецификацию и кабельный журнал.
3. Запрашивает у LLM JSON по оборудованию.
4. Запрашивает у LLM JSON по кабелям.
5. Собирает итоговый `validated.json`.
6. Обогащает данные.
7. Сливает кабельные таблицы.
8. Генерирует документы.

## Что важно после последних изменений

- Пайплайн больше не должен останавливаться только из-за невалидного JSON.
- Если JSON от модели не парсится, скрипт пишет предупреждение в лог и продолжает работу с fallback-структурой.
- Диагностические сырые JSON-ответы сохраняются в папку проекта.
- Добавлен дневник запусков:
  - локальный CSV: `Output/_journal/pipeline_runs.csv`
  - локальный JSONL: `Output/_journal/pipeline_runs.jsonl`
  - опционально онлайн через webhook: `PIPELINE_JOURNAL_WEBHOOK_URL`

## Структура проекта

- [`run_auto_pipeline.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/run_auto_pipeline.py) — основной автоматический пайплайн.
- [`main.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/main.py) — альтернативный/более старый пайплайн.
- [`run_preprocessing.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/run_preprocessing.py) — отдельная предварительная обработка спецификаций.
- [`run_cables_processing.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/run_cables_processing.py) — отдельная обработка кабельных журналов.
- [`renderer/`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/renderer) — рендер Word/PDF.
- [`extractor/`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/extractor) — извлечение текста и JSON.
- [`llm/`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/llm) — клиенты LLM.
- [`_tools/`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/_tools) — вспомогательные утилиты.
- [`schema.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/schema.py) — JSON-схема.
- [`config.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/config.py) — загрузка конфигурации.

## Поддерживаемые входы

### `PDF`

Используется для проектов, где спецификация и кабельный журнал лежат в одном PDF.

Что делает пайплайн:

1. Извлекает текст из всех страниц.
2. Пытается автоматически отделить спецификацию от кабельного журнала.
3. При `interactive=True` позволяет вручную задать страницы для спецификации и кабелей.

### `XLSX`

Используется для Excel-спецификаций и журналов.

Что делает пайплайн:

1. Считывает листы.
2. Пытается по названиям и содержимому определить, какие листы относятся к спецификации, а какие к кабелям.
3. При `interactive=True` позволяет вручную выбрать листы.

### `JSON`

Используется, если у вас уже есть исходная JSON-структура проекта.

Что делает пайплайн:

1. Пропускает шаг выделения оборудования через LLM.
2. Пытается использовать входной JSON как основу.
3. Если входной JSON повреждён, продолжает работу с пустой безопасной структурой и пишет предупреждение.

## Основной запуск

### Запуск из CLI

```powershell
python run_auto_pipeline.py --mode once
```

### Обработка конкретного файла

```powershell
python run_auto_pipeline.py --mode file --file "c:\temp\3\pdf\project.pdf"
```

### Режим слежения за папкой

```powershell
python run_auto_pipeline.py --mode watch
```

## Ключевые параметры

- `--mode`
  - `watch` — постоянно следить за папкой.
  - `once` — один раз обработать всё, что найдено во входной папке.
  - `file` — обработать только явно указанные файлы.
- `--file` — путь к файлу, можно указывать несколько раз.
- `--watch-dir` — входная папка.
- `--output-dir` — базовая папка результата.
- `--processed-dir` — папка для уже обработанных файлов.
- `--error-dir` — папка для файлов с критическими ошибками.
- `--action`
  - `full` — полный цикл.
  - `render` — только рендер из существующего `validated.json`.
  - `skip` — пропуск.
- `--spec-pages` — ручной выбор страниц спецификации в PDF.
- `--cable-pages` — ручной выбор страниц кабельного журнала в PDF.
- `--spec-sheets` — ручной выбор листов спецификации в Excel.
- `--cable-sheets` — ручной выбор листов кабельного журнала в Excel.
- `--force-cables-regen` — перегенерировать `cables_parsed.json`, даже если он уже есть.
- `--llm-provider` — `gemini`, `openrouter`, `ollama`.
- `--model-equipment` — модель для шага оборудования.
- `--model-cables` — модель для шага кабелей.
- `--model-main` — модель для сборки итогового JSON.

## Запуск из IDE

В [`run_auto_pipeline.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/run_auto_pipeline.py) есть блок ручных настроек:

- `USE_SCRIPT_RUN_SETTINGS`
- `SCRIPT_MODE`
- `SCRIPT_ACTION`
- `SCRIPT_INTERACTIVE`
- `SCRIPT_LLM_PROVIDER`
- `SCRIPT_MODEL_EQUIPMENT`
- `SCRIPT_MODEL_CABLES`
- `SCRIPT_MODEL_MAIN`

Если `USE_SCRIPT_RUN_SETTINGS = True`, эти значения переопределяют CLI-аргументы.

## Как проходит обработка файла

### Шаг 1. Чтение исходника

Скрипт загружает `PDF`, `XLSX` или `JSON`, извлекает полный текст и сохраняет служебные файлы:

- `full_text.txt`
- `debug_spec_text.txt`
- `debug_spec_text_manual.txt` при ручном выборе
- `debug_cable_text_used.txt`

### Шаг 2. Анализ оборудования

Если вход не `JSON`, текст спецификации отправляется в LLM по промпту `PROMPT_EQUIPMENT`.

Результат сохраняется в:

- `equipment_raw.json`

Если JSON от модели невалиден:

- пайплайн не падает
- пишется предупреждение в лог
- сохраняется `equipment_invalid.json.txt`
- используется пустой список оборудования

### Шаг 3. Анализ кабельного журнала

Кабельный текст отправляется в LLM по промпту `PROMPT_CABLES`.

Результат сохраняется в:

- `cables_parsed.json`

Если JSON от модели невалиден:

- пайплайн не падает
- сохраняется `cables_invalid.json.txt`
- подставляются пустые кабельные таблицы

### Шаг 4. Сборка основного JSON

Основной промпт строится на базе:

- первой страницы/заголовка проекта
- предварительного списка оборудования
- схемы из `schema.py`

Результат сохраняется в:

- `validated.json`

Если JSON от модели невалиден:

- пайплайн не падает
- сохраняется `validated_invalid.json.txt`
- `validated.json` формируется из fallback-структуры

### Шаг 5. Обогащение

Запускается `_tools/enrich_rationale.py`, который дополняет обоснования.

Если шаг падает:

- пайплайн продолжает выполнение
- ошибка уходит в лог и дневник

### Шаг 6. Merge

Если есть `cables_parsed.json`, выполняется merge через [`_tools/validate_merged_json.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/_tools/validate_merged_json.py).

Что важно:

- схема всё ещё проверяется
- при ошибке проверки пайплайн не останавливается
- merged-версия сохраняется как `validated_merged.json`
- после merge итог снова записывается в `validated.json`

### Шаг 7. Рендер

Рендер запускается через [`renderer/render_pnr.py`](/c:/Users/n.kudrya/PycharmProjects/Pnr_generator_Gemini/renderer/render_pnr.py).

Ожидается, что в папке проекта уже лежит `validated.json`.

## Что лежит в папке результата

Для каждого проекта создаётся каталог:

```text
Output/<имя_проекта>/
```

Типичные файлы внутри:

- `full_text.txt`
- `debug_spec_text.txt`
- `debug_spec_text_manual.txt`
- `debug_cable_text_used.txt`
- `equipment_raw.json`
- `cables_parsed.json`
- `validated.json`
- `validated_merged.json`
- `source_input.json`
- `source_input_invalid.json.txt`
- `equipment_invalid.json.txt`
- `cables_invalid.json.txt`
- `validated_invalid.json.txt`
- итоговые `.docx` / `.pdf`

Не все файлы появляются всегда. Диагностические файлы создаются только при проблемах соответствующего этапа.

## Дневник запусков

### Локальный дневник

Теперь каждый запуск фиксируется в:

- `Output/_journal/pipeline_runs.csv`
- `Output/_journal/pipeline_runs.jsonl`

Записываются поля:

- `timestamp`
- `project`
- `source_file`
- `status`
- `action`
- `llm_provider`
- `equipment_model`
- `cables_model`
- `main_model`
- `output_dir`
- `issues`

Это уже удобно для контроля очереди, ошибок и повторных прогонов.

### Онлайн-дневник

Самый практичный вариант сейчас: `Google Sheets` через `Apps Script Web App`.

Схема такая:

1. Создаёте Google Таблицу.
2. В `Apps Script` публикуете веб-приложение, принимающее `POST` с JSON.
3. В окружении задаёте `PIPELINE_JOURNAL_WEBHOOK_URL`.
4. Скрипт после каждого файла отправляет туда запись дневника.

Если webhook недоступен:

- пайплайн не падает
- запись всё равно остаётся в локальном CSV/JSONL

### Почему это лучше обычной локальной таблицы

- есть локальный резерв без сети
- есть онлайн-видимость для нескольких людей
- Google Sheets проще для диспетчеризации, чем писать отдельную БД

## Рекомендация по онлайн-дневнику

Если нужен быстрый и практичный вариант без отдельного сервера, рекомендую такой стек:

1. Локально оставляем `CSV + JSONL`.
2. Для онлайна используем `Google Sheets + Apps Script webhook`.

Почему именно так:

- внедряется быстро
- не требует отдельного backend
- легко фильтровать проблемные файлы
- удобно делиться с коллегами

Если потом потребуется серьёзная эксплуатация, следующий шаг:

1. `SQLite/PostgreSQL` как основной журнал.
2. Google Sheets только как витрина или отчёт.

## Переменные окружения

Сейчас для работы актуальны:

- ключи LLM из `.env` / `config.py`
- `PIPELINE_JOURNAL_WEBHOOK_URL` — необязательный webhook для онлайн-дневника

Пример для PowerShell:

```powershell
$env:PIPELINE_JOURNAL_WEBHOOK_URL="https://script.google.com/macros/s/XXXX/exec"
python run_auto_pipeline.py --mode once
```

## Типовые проблемы

### Модель вернула битый JSON

Теперь это не критическая ошибка.

Что произойдёт:

- будет предупреждение в логах
- создастся диагностический `*.txt`
- пайплайн продолжит работу на fallback-структуре

### Нет кабельного журнала

Это допустимо.

Что произойдёт:

- будут подставлены пустые кабельные таблицы
- рендер всё равно попытается выполниться

### Повреждён входной `JSON`

Что произойдёт:

- пайплайн не остановится на этом месте
- будет создан диагностический файл
- скрипт продолжит работу с безопасной пустой структурой

## Что имеет смысл улучшить дальше

1. Вынести настройки дневника в `config.py`.
2. Добавить отдельный статус `warning`, если файл обработан, но с fallback-данными.
3. Добавить идентификатор запуска и длительность обработки.
4. Перестать хранить большие паузы `time.sleep(300)` в основном потоке или сделать их настраиваемыми.
5. Добавить шаблон Google Apps Script прямо в репозиторий.

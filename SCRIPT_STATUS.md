# Статус Сценариев

## Основной сценарий

- `run_auto_pipeline.py`

Это основной production entrypoint проекта. Новые доработки пайплайна нужно в первую очередь вносить сюда и в общие модули, от которых он зависит.

## Совместимость / legacy

- `main.py`
- `run_preprocessing.py`
- `run_cables_processing.py`
- `run_spec_batch.py`

Эти скрипты оставлены для совместимости, разовых задач и старых сценариев. Они не должны становиться местом для новой основной логики.

## Общие рабочие модули

- `config.py`
- `extractor/`
- `llm/`
- `renderer/`
- `_tools/validate_merged_json.py`

## Tooling / experimental

- `_tools/parsing_cable_2.py`
- `_tools/parsing_ksb.py`
- `_tools/parsing_excel_cable.py`
- остальные служебные скрипты в `_tools/`

Эти файлы можно использовать как источник идей и подготовленных заготовок, но не считать их canonical production flow без отдельной интеграции.

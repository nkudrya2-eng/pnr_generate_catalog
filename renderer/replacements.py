import re
from docx.document import Document as _Document
from docx.text.paragraph import Paragraph
from docx.table import _Cell

# Регулярка ищет {{ ключ }} или {{ключ}}
PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*([\w\.]+)\s*\}\}")


def get_nested_value(data: dict, key_path: str):
    """
    Ищет значение по ключу 'project.title'.
    Если ключа нет — возвращает None.
    """
    keys = key_path.split('.')
    value = data
    try:
        for k in keys:
            # Если value это словарь, идем глубже
            if isinstance(value, dict):
                value = value.get(k)
            else:
                return None  # Путь прервался (например, ожидался dict, а там str)

            if value is None:
                return None
        return value
    except Exception:
        return None


def _replace_text_in_paragraph(paragraph: Paragraph, context: dict):
    # Если в параграфе вообще нет '{{', пропускаем его для скорости
    if "{{" not in paragraph.text:
        return

    text = paragraph.text

    def repl(match):
        key_path = match.group(1)  # получаем "project.project_code"
        val = get_nested_value(context, key_path)

        # Если значение нашли — возвращаем его как строку
        if val is not None:
            return str(val)

        # Если значения нет — ВОЗВРАЩАЕМ ПЛЕЙСХОЛДЕР ОБРАТНО
        # Это чтобы не "ломать" документ пустыми местами, если ошибся в ключе
        return match.group(0)

    new_text = PLACEHOLDER_PATTERN.sub(repl, text)

    # Если замен не было — ничего не трогаем (сохраняем форматирование)
    if new_text != paragraph.text:
        # ВНИМАНИЕ: Этот метод сбрасывает жирный/курсив внутри параграфа,
        # делая весь текст параграфа одинаковым.
        # Для python-docx это неизбежная плата за простоту функции.
        paragraph.clear()
        paragraph.add_run(new_text)


def replace_placeholders(doc: _Document, context: dict):
    # Проход по параграфам
    for p in doc.paragraphs:
        _replace_text_in_paragraph(p, context)

    # Проход по таблицам
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                # В ячейках тоже есть параграфы
                for p in cell.paragraphs:
                    _replace_text_in_paragraph(p, context)
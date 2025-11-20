# prompt/builder.py
from pathlib import Path


class PromptBuilder:
    """Формирует промпт по шаблону."""

    def __init__(self, template_path: Path, schema_json: str):
        self.schema_json = schema_json
        self.template = (
            template_path.read_text(encoding="utf-8")
            if template_path.exists()
            else self._default_template()
        )

    def _default_template(self):
        return (
            "Ты — эксперт.\n"
            "Верни валидный JSON:\n{schema}\n\n"
            "ДАННЫЕ:\n{rows}"
        )

    def build(self, full_text: str, filename: str) -> str:
        """Подставляет значения в шаблон."""
        return (
            self.template
            .replace("{schema}", self.schema_json)
            .replace("{rows}", full_text)
            .replace("{filename}", filename)
        )

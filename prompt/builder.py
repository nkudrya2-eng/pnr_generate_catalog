# prompt/builder.py
from pathlib import Path


class PromptBuilder:
    """Формирует промпт по шаблону, адаптированно под тип LLM."""

    def __init__(self, template_path: Path, schema_json: str, service: str):
        """
        service: "ollama", "gemini", "openrouter", "openai"
        """
        self.schema_json = schema_json
        self.service = service.lower()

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
        """
        Генерирует финальный промпт.
        Для Ollama кастомная модель уже содержит системный промпт → передаём только данные.
        Для остальных сервисов → подставляем всю инструкцию.
        """

        # -------------------------------
        # РЕЖИМ OLLAMA
        # -------------------------------
        if self.service == "ollama":
            # Вся логика и инструкции уже в Modelfile (system_prompt).
            # Поэтому Ollama должна получить только DOCX_TEXT.
            return full_text

        # -------------------------------
        # РЕЖИМЫ GEMINI / OPENROUTER / OPENAI
        # -------------------------------
        return (
            self.template
                .replace("{schema}", self.schema_json)
                .replace("{rows}", full_text)
                .replace("{filename}", filename)
        )

# extractor/json_utils.py
import re
from loguru import logger


class JsonFinder:

    @staticmethod
    def extract_first_json(text: str) -> str | None:
        """Ищет первый JSON-объект в тексте."""
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if not m:
            logger.warning("JSON не найден в ответе LLM")
            return None
        return m.group(0)

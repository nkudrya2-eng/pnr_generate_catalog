# extractor/json_utils.py
import json
import re
from loguru import logger


class JsonFinder:

    @staticmethod
    def extract_first_json(text: str) -> str | None:
        """Ищет первый завершенный JSON-объект или массив в тексте."""
        if not text:
            logger.warning("JSON не найден в ответе LLM")
            return None

        decoder = json.JSONDecoder()
        starts: list[int] = []
        object_match = re.search(r"\{", text)
        array_match = re.search(r"\[", text)
        if object_match:
            starts.append(object_match.start())
        if array_match:
            starts.append(array_match.start())

        if not starts:
            logger.warning("JSON не найден в ответе LLM")
            return None

        for start in sorted(starts):
            try:
                _, end = decoder.raw_decode(text[start:])
                return text[start:start + end]
            except json.JSONDecodeError:
                continue

        logger.warning("Не удалось извлечь завершенный JSON из ответа LLM")
        return None

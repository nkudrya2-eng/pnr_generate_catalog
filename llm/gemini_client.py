# llm/gemini_client.py
import google.generativeai as genai
from .base import LLMClient
from loguru import logger


class GeminiLLM(LLMClient):

    def __init__(self, model: str, api_key: str):
        genai.configure(api_key=api_key)

        # 1. Задаем конфигурацию для генерации
        generation_config = {
            "temperature": 0.2,
            # Можно добавить и другие параметры, например:
            # "max_output_tokens": 2048,
        }

        # 2. Задаем системную инструкцию (роль)
        system_instruction = "Ты — опытный инженер по пусконаладке АСУ ТП с 15-летним стажем. Ты специализируешься на промышленных объектах. Верни валидный JSON"

        # 3. Передаем параметры при создании модели
        self.model = genai.GenerativeModel(
            model_name="gemini-2.5-flash",
            generation_config=generation_config,
            system_instruction=system_instruction,
            # safety_settings=... # можно также настроить безопасность
        )

    def generate(self, prompt: str) -> str:
        # Теперь при каждом вызове этой функции, модель будет следовать
        # заданным в __init__ инструкциям и настройкам.
        logger.info(f"[Gemini] model={self.model}")
        resp = self.model.generate_content(prompt)
        return resp.text
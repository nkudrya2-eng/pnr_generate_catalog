# llm/gemini_client_2.py
from __future__ import annotations

import time
from google import genai
from google.genai import types
from loguru import logger
from typing import List, Optional

from .base import LLMClient


class GeminiLLM(LLMClient):
    def __init__(self, model: str, api_keys: List[str], system_instruction: str = None):
        if not api_keys or not all(isinstance(k, str) and k.strip() for k in api_keys):
            raise ValueError("GeminiLLM: api_keys must be a non-empty list of non-empty strings")

        self.api_keys = [k.strip() for k in api_keys]
        self._key_idx = 0
        print("Gemini API keys loaded:", len(self.api_keys))

        if not system_instruction:
            system_instruction = """
ТЫ — ВЕДУЩИЙ ИНЖЕНЕР ПО ПУСКОНАЛАДОЧНЫМ РАБОТАМ (ПНР) С ОПЫТОМ >15 ЛЕТ.
Твоя специализация: АСУ ТП, СКУД, АПС, СОУЭ и промышленные сети.
Твоя задача: Преобразовать неструктурированное описание проекта в строгую сметную структуру в формате JSON.
СТРОГИЕ ОГРАНИЧЕНИЯ:
1. НЕ выдумывай оборудование, которого нет в тексте.
2. НЕ придумывай количество. Если не указано — ставь 1.
3. Точность превыше всего.
"""

        self.model_name = model
        self.system_instruction = system_instruction

        # Конфигурация для нового SDK (google-genai)
        self.config = types.GenerateContentConfig(
            temperature=0.0,
            response_mime_type="application/json",
            system_instruction=self.system_instruction,
            safety_settings=[
                types.SafetySetting(category="HARM_CATEGORY_HATE_SPEECH", threshold="BLOCK_NONE"),
                types.SafetySetting(category="HARM_CATEGORY_HARASSMENT", threshold="BLOCK_NONE"),
                types.SafetySetting(category="HARM_CATEGORY_SEXUALLY_EXPLICIT", threshold="BLOCK_NONE"),
                types.SafetySetting(category="HARM_CATEGORY_DANGEROUS_CONTENT", threshold="BLOCK_NONE"),
            ]
        )

        # Модель создаём “лениво” после configure(api_key=...),
        # иначе она “прилипнет” к первому ключу.
        # В новом SDK клиент хранит ключ.
        self._client: Optional[genai.Client] = None
        self._configured_key: Optional[str] = None

    def _next_key(self) -> str:
        key = self.api_keys[self._key_idx % len(self.api_keys)]
        self._key_idx = (self._key_idx + 1) % len(self.api_keys)
        return key

    def _ensure_client_for_key(self, api_key: str) -> None:
        if self._configured_key == api_key and self._client is not None:
            return

        # Инициализация клиента нового SDK
        self._client = genai.Client(api_key=api_key)
        self._configured_key = api_key

    def generate(self, prompt: str) -> str:
        logger.info(f"[Gemini] Sending request to {self.model_name} with key pool size={len(self.api_keys)}...")

        last_error: Optional[Exception] = None

        # Пытаемся каждым ключом максимум по одному разу на один запрос
        for attempt in range(len(self.api_keys)):
            api_key = self._next_key()
            try:
                self._ensure_client_for_key(api_key)

                resp = self._client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config=self.config
                )

                if not resp.text:
                    logger.warning(f"[Gemini] Empty response or blocked.")
                    return "{}"

                return resp.text

            except Exception as e:
                # Обработка ошибок нового SDK (и общих)
                err_msg = str(e)

                # Невалидный/отозванный ключ - просто переключаемся на следующий
                if (
                    "API_KEY_INVALID" in err_msg
                    or "API Key not found" in err_msg
                    or "Please pass a valid API key" in err_msg
                    or "INVALID_ARGUMENT" in err_msg and "API key" in err_msg.lower()
                ):
                    last_error = e
                    logger.warning(
                        f"[Gemini] Invalid API key on key#{attempt+1}/{len(self.api_keys)}. Switching key..."
                    )
                    continue
                
                # 429/403/Quota - переключаем ключ
                if "429" in err_msg or "403" in err_msg or "Quota" in err_msg or "Resource" in err_msg:
                    last_error = e
                    logger.warning(f"[Gemini] Rate limit/quota on key#{attempt+1}/{len(self.api_keys)}: {e}. Switching key...")
                    continue
                
                # 503/500/Overloaded - ждем и переключаем
                if "503" in err_msg or "500" in err_msg or "Overloaded" in err_msg or "high demand" in err_msg:
                    last_error = e
                    logger.warning(f"[Gemini] Server overloaded (503) on key#{attempt+1}/{len(self.api_keys)}. Waiting 5s before switch...")
                    time.sleep(5)
                    continue
                
                last_error = e
                logger.exception(f"[Gemini] Unexpected error on key#{attempt+1}/{len(self.api_keys)}: {e}")
                continue

        # если все ключи “упали”
        if last_error:
            if (
                "API_KEY_INVALID" in str(last_error)
                or "API Key not found" in str(last_error)
                or "Please pass a valid API key" in str(last_error)
            ):
                raise RuntimeError("Все Gemini API ключи недействительны или отозваны. Обнови GEMINI_API_KEYS в .env.")
            raise last_error
        return "{}"

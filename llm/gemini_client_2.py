# llm/gemini_client_2.py
from __future__ import annotations

import json
import google.generativeai as genai
from google.api_core import exceptions as google_exceptions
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

        self.generation_config = {
            "temperature": 0.0,
            "response_mime_type": "application/json",
        }

        self.safety_settings = {
            genai.types.HarmCategory.HARM_CATEGORY_HATE_SPEECH: genai.types.HarmBlockThreshold.BLOCK_NONE,
            genai.types.HarmCategory.HARM_CATEGORY_HARASSMENT: genai.types.HarmBlockThreshold.BLOCK_NONE,
            genai.types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT: genai.types.HarmBlockThreshold.BLOCK_NONE,
            genai.types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT: genai.types.HarmBlockThreshold.BLOCK_NONE,
        }

        # Модель создаём “лениво” после configure(api_key=...),
        # иначе она “прилипнет” к первому ключу.
        self._model: Optional[genai.GenerativeModel] = None
        self._configured_key: Optional[str] = None

    def _next_key(self) -> str:
        key = self.api_keys[self._key_idx % len(self.api_keys)]
        self._key_idx = (self._key_idx + 1) % len(self.api_keys)
        return key

    def _ensure_client_for_key(self, api_key: str) -> None:
        if self._configured_key == api_key and self._model is not None:
            return

        genai.configure(api_key=api_key)
        self._model = genai.GenerativeModel(
            model_name=self.model_name,
            generation_config=self.generation_config,
            system_instruction=self.system_instruction,
            safety_settings=self.safety_settings,
        )
        self._configured_key = api_key

    def generate(self, prompt: str) -> str:
        logger.info(f"[Gemini] Sending request to {self.model_name} with key pool size={len(self.api_keys)}...")

        last_error: Optional[Exception] = None

        # Пытаемся каждым ключом максимум по одному разу на один запрос
        for attempt in range(len(self.api_keys)):
            api_key = self._next_key()
            try:
                self._ensure_client_for_key(api_key)

                resp = self._model.generate_content(prompt)

                if resp.prompt_feedback and resp.prompt_feedback.block_reason:
                    logger.warning(f"[Gemini] Request blocked: {resp.prompt_feedback.block_reason}")
                    return "{}"

                return resp.text

            except (google_exceptions.ResourceExhausted, google_exceptions.TooManyRequests) as e:
                # квота/429 — переключаем ключ
                last_error = e
                logger.warning(f"[Gemini] Rate limit/quota on key#{attempt+1}/{len(self.api_keys)}: {e}. Switching key...")
                continue

            except (google_exceptions.ServiceUnavailable, google_exceptions.DeadlineExceeded) as e:
                # временные — тоже можно перебрать ключи
                last_error = e
                logger.warning(f"[Gemini] Temporary error on key#{attempt+1}/{len(self.api_keys)}: {e}. Switching key...")
                continue

            except google_exceptions.GoogleAPICallError as e:
                # остальные API ошибки — обычно смысла перебирать ключи меньше,
                # но можно попробовать ещё 1 ключ (оставим как есть: перебор продолжится).
                last_error = e
                logger.error(f"[Gemini] API error on key#{attempt+1}/{len(self.api_keys)}: {e}")
                continue

            except ValueError as e:
                # например, resp.text недоступен из-за блокировок
                logger.error(f"[Gemini] Response blocked or invalid: {e}")
                return "{}"

            except Exception as e:
                last_error = e
                logger.exception(f"[Gemini] Unexpected error on key#{attempt+1}/{len(self.api_keys)}: {e}")
                continue

        # если все ключи “упали”
        if last_error:
            raise last_error
        return "{}"

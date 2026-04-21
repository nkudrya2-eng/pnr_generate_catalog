# llm/openrouter_client.py
import httpx
from .base import LLMClient
from loguru import logger


class OpenRouterLLM(LLMClient):

    def __init__(self, model: str, api_key: str, base_url: str):
        self.model = model
        self.api_key = api_key
        self.url = f"{base_url}/chat/completions"

    def generate(
        self,
        prompt: str,
        response_format: dict | None = None,
        system_message: str | None = None,
    ) -> str:
        logger.info(f"[OpenRouter] model={self.model}")

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_message or "Отвечай только JSON."},
                {"role": "user", "content": prompt}
            ],
            "temperature": 0
        }
        if response_format is not None:
            payload["response_format"] = response_format

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json"
        }

        with httpx.Client(timeout=600) as client:
            resp = client.post(self.url, json=payload, headers=headers)
            resp.raise_for_status()

            return resp.json()["choices"][0]["message"]["content"]

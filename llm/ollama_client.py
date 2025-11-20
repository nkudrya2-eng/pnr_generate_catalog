# llm/ollama_client.py
from .base import LLMClient
from ollama import Client
from loguru import logger


class OllamaLLM(LLMClient):

    def __init__(self, host: str, model: str, token: str | None):
        self.host = host
        headers = {"Authorization": f"Bearer {token}"} if token else None
        self.client = Client(host=host, headers=headers)
        self.model = model

    def generate(self, prompt: str) -> str:
        logger.info(f"[Ollama] model={self.model}")
        resp = self.client.chat(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            stream=False
        )
        return resp["message"]["content"]

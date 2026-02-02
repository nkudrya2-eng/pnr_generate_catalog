from .base import LLMClient
from ollama import Client
from loguru import logger
import time


class OllamaLLM(LLMClient):

    def __init__(self, host: str, model: str, token: str | None):
        headers = {"Authorization": f"Bearer {token}"} if token else None
        self.client = Client(host=host, headers=headers)
        self.model = model

    def generate(self, prompt: str) -> str:
        logger.info(f"[Ollama] model={self.model}")

        start = time.time()

        resp = self.client.generate(
            model=self.model,
            prompt=prompt,
            stream=False
        )

        end = time.time()

        # ---------------------------
        #  Вытаскиваем статистику
        # ---------------------------
        stats = {}
        stats["prompt_tokens"] = resp.get("prompt_eval_count")
        stats["prompt_time_ms"] = resp.get("prompt_eval_duration", 0) / 1_000_000

        stats["completion_tokens"] = resp.get("eval_count")
        stats["completion_time_ms"] = resp.get("eval_duration", 0) / 1_000_000

        stats["total_time_ms"] = (end - start) * 1000
        stats["tokens_per_second"] = (
            stats["completion_tokens"] / (stats["completion_time_ms"] / 1000)
            if stats["completion_time_ms"]
            else None
        )

        logger.info(f"[Ollama] prompt_tokens={stats['prompt_tokens']}, "
                    f"completion_tokens={stats['completion_tokens']}")

        logger.info(f"[Ollama] prompt_time={stats['prompt_time_ms']:.1f} ms, "
                    f"completion_time={stats['completion_time_ms']:.1f} ms, "
                    f"total={stats['total_time_ms']:.1f} ms")

        if stats["tokens_per_second"]:
            logger.info(f"[Ollama] speed={stats['tokens_per_second']:.1f} tok/s")

        # Ответ модели
        content = resp.get("response", "")

        return content

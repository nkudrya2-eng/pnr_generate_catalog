# llm/base.py
from abc import ABC, abstractmethod


class LLMClient(ABC):

    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Возвращает текстовый ответ LLM."""
        pass

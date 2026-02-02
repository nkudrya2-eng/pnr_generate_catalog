# llm/factory.py
from .ollama_client import OllamaLLM
from .gemini_client_2 import GeminiLLM
from .openrouter_client import OpenRouterLLM


def create_llm(cfg):
    """Фабрика клиентов LLM."""

    if cfg.service == "ollama":
        return OllamaLLM(
            host=cfg.ollama_host,
            model=cfg.ollama_model,
            token=cfg.ollama_token
        )

    if cfg.service == "gemini":
        keys = cfg.gemini_api_keys

        if not keys:
            raise ValueError("Gemini selected but no API keys provided")

        return GeminiLLM(
            model=cfg.gemini_model,
            api_keys=keys,
        )

    # DEFAULT → OpenRouter
    real_model = cfg.openrouter_models.get(cfg.model, cfg.model)
    return OpenRouterLLM(
        model=real_model,
        api_key=cfg.openrouter_api_key,
        base_url=cfg.openrouter_base_url
    )

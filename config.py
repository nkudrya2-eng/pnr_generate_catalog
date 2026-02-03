"""Project configuration for paths, LLM providers, and runtime toggles."""
from dataclasses import dataclass
from pathlib import Path
import json
from typing import List

# Импорт твоей схемы как в оригинале
from schema import JSON_SCHEMA


@dataclass
class Config:
    # --- Основные пути ---
    base_dir: Path
    output_dir: Path
    prompt_file: Path
    schema_json: str

    # --- Сервисы LLM ---
    service: str                # "ollama" / "gemini" / "openrouter"
    model: str                 # базовая модель для сервиса

    # --- Ollama Cloud ---
    ollama_host: str
    ollama_model: str
    ollama_token: str

    # --- Gemini ---
    gemini_api_key: str                  # старое поле (для совместимости)
    gemini_api_keys: List[str] | None    # НОВОЕ поле
    gemini_model: str

    # --- OpenRouter ---
    openrouter_api_key: str
    openrouter_base_url: str
    openrouter_models: dict

    # --- Общие параметры ---
    debug_mode: bool
    initial_delay_sec: int
    per_file_delay_sec: int
    use_llm: bool = True

    @staticmethod
    def load():
        """Loads a static config. Adjust values here for your environment."""
        base = Path(r"c:/temp/2")

        return Config(
            base_dir=base,
            output_dir=base / "Output",
            prompt_file=base / "prompt_pnr_full.txt",
            #prompt_file=base / "prompt_pnr_full_ПТР_Ермак.txt",
            schema_json=json.dumps(JSON_SCHEMA, ensure_ascii=False, indent=2),

            # ----------- LLM: основной выбор -----------
            service="gemini",      # openrouter / ollama / gemini
            #model="gemini-2.5-flash",
            model="gemini-flash-latest",
            # service="ollama",  # Используем только Ollama
            # model="qwen3-pnr",
            # ----------- OLLAMA CLOUD -----------
            # ollama_host="https://ollama.com",
            # ollama_model="qwen3-coder:480b-cloud",
            # ollama_token="844e2fa49ecb4016853bf080a5f3d8e1.QnYA8rgr9R0c5au0papanL7L",
            ollama_host="http://localhost:11434",  # Локальный сервер Ollama
            ollama_model="qwen3-pnr",  # Имя модели (без версии)
            ollama_token="",  # Токен не требуется для локальной модели
            # ----------- GEMINI -----------
            gemini_api_key="",
            gemini_api_keys=[
                "AIzaSyBoRPAe3T5Ve4FyNSJxei9gu8F_FoTCq4w",
                "AIzaSyDaKxuVoacZ3zgU1iBwEQS_RCFb01WyD0k",
                "AIzaSyAxCF8Lg7MVsXPNsYg8BokLH1Y7cqUUyik",
            ],
            gemini_model="gemini-2.5-pro",

            # ----------- OPENROUTER -----------
            openrouter_api_key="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",
            openrouter_base_url="https://openrouter.ai/api/v1",
            openrouter_models={
                "qwen3-coder":      "qwen/qwen3-coder",
                "qwen3-235b":       "qwen/qwen3-235b-a22b",
                "qwen2.5-72b":      "qwen/qwen2.5-72b-instruct",
                "llama3.1-70b":     "meta-llama/llama-3.1-70b-instruct",
                "best":             "qwen/qwen3-coder"
            },

            # ----------- DEBUG + таймеры -----------
            debug_mode=True,
            initial_delay_sec=1,       # перед стартом
            per_file_delay_sec=0,    # пауза после успешного файла
            use_llm=True
        )

    def normalize(self):
        """Normalizes gemini_api_keys from gemini_api_key if needed."""
        if self.gemini_api_keys:
            return

        if self.gemini_api_key:
            self.gemini_api_keys = [
                k.strip()
                for k in self.gemini_api_key.split(",")
                if k.strip()
            ]


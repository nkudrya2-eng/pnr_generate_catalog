"""Central project configuration loaded from .env/environment variables."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import List

from schema import JSON_SCHEMA


def _read_dotenv(dotenv_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not dotenv_path.exists():
        return values

    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key:
            values[key] = value
    return values


def _env(name: str, dotenv_values: dict[str, str], default: str = "") -> str:
    return os.getenv(name, dotenv_values.get(name, default)).strip()


def _env_bool(name: str, dotenv_values: dict[str, str], default: bool) -> bool:
    raw = _env(name, dotenv_values, "1" if default else "0").lower()
    return raw in {"1", "true", "yes", "y", "on"}


def _env_int(name: str, dotenv_values: dict[str, str], default: int) -> int:
    raw = _env(name, dotenv_values, str(default))
    try:
        return int(raw)
    except ValueError:
        return default


def _env_list(name: str, dotenv_values: dict[str, str]) -> List[str]:
    raw = _env(name, dotenv_values, "")
    if not raw:
        return []
    normalized = raw.replace(";", ",").replace("\n", ",")
    return [chunk.strip() for chunk in normalized.split(",") if chunk.strip()]


def _resolve_path(raw_value: str, *, project_root: Path) -> Path:
    path = Path(raw_value).expanduser()
    if not path.is_absolute():
        path = (project_root / path).resolve()
    return path


def _default_prompt_file(project_root: Path, runtime_base_dir: Path) -> Path:
    repo_prompt = project_root / "prompt_pnr_full.txt"
    if repo_prompt.exists():
        return repo_prompt
    return runtime_base_dir / "prompt_pnr_full.txt"


@dataclass
class Config:
    # --- Корневые пути ---
    project_root: Path
    runtime_base_dir: Path
    base_dir: Path
    output_dir: Path
    watch_dir: Path
    processed_dir: Path
    error_dir: Path
    templates_dir: Path
    preprocess_input_dir: Path
    preprocess_output_dir: Path
    cables_input_dir: Path
    projects_dir: Path
    spec_batch_target_dir: Path
    prompt_file: Path
    pnr_template: Path
    pmi_template: Path
    schema_json: str

    # --- Сервисы LLM ---
    service: str
    model: str

    # --- Ollama ---
    ollama_host: str
    ollama_model: str
    ollama_token: str
    cable_llm_service: str

    # --- Gemini ---
    gemini_api_key: str
    gemini_api_keys: List[str] | None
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
    def load() -> "Config":
        project_root = Path(__file__).resolve().parent
        dotenv_values = _read_dotenv(project_root / ".env")

        runtime_base_dir = _resolve_path(
            _env("PNR_BASE_DIR", dotenv_values, r"c:/temp/3"),
            project_root=project_root,
        )
        output_dir = _resolve_path(
            _env("PNR_OUTPUT_DIR", dotenv_values, str(runtime_base_dir / "Output")),
            project_root=project_root,
        )
        templates_dir = _resolve_path(
            _env("PNR_TEMPLATES_DIR", dotenv_values, str(runtime_base_dir / "templates")),
            project_root=project_root,
        )
        prompt_file = _resolve_path(
            _env("PNR_PROMPT_FILE", dotenv_values, str(_default_prompt_file(project_root, runtime_base_dir))),
            project_root=project_root,
        )

        gemini_api_key = _env("GEMINI_API_KEY", dotenv_values, "")
        gemini_api_keys = _env_list("GEMINI_API_KEYS", dotenv_values)
        if not gemini_api_keys and gemini_api_key:
            gemini_api_keys = [gemini_api_key]

        config = Config(
            project_root=project_root,
            runtime_base_dir=runtime_base_dir,
            base_dir=_resolve_path(
                _env("PNR_BASE_INPUT_DIR", dotenv_values, str(runtime_base_dir)),
                project_root=project_root,
            ),
            output_dir=output_dir,
            watch_dir=_resolve_path(
                _env("PNR_WATCH_DIR", dotenv_values, str(runtime_base_dir / "pdf")),
                project_root=project_root,
            ),
            processed_dir=_resolve_path(
                _env("PNR_PROCESSED_DIR", dotenv_values, str(runtime_base_dir / "Processed")),
                project_root=project_root,
            ),
            error_dir=_resolve_path(
                _env("PNR_ERROR_DIR", dotenv_values, str(runtime_base_dir / "Errors")),
                project_root=project_root,
            ),
            templates_dir=templates_dir,
            preprocess_input_dir=_resolve_path(
                _env("PNR_PREPROCESS_INPUT_DIR", dotenv_values, str(runtime_base_dir)),
                project_root=project_root,
            ),
            preprocess_output_dir=_resolve_path(
                _env("PNR_PREPROCESS_OUTPUT_DIR", dotenv_values, str(runtime_base_dir)),
                project_root=project_root,
            ),
            cables_input_dir=_resolve_path(
                _env("PNR_CABLES_INPUT_DIR", dotenv_values, str(runtime_base_dir / "cables")),
                project_root=project_root,
            ),
            projects_dir=_resolve_path(
                _env("PNR_PROJECTS_DIR", dotenv_values, str(runtime_base_dir)),
                project_root=project_root,
            ),
            spec_batch_target_dir=_resolve_path(
                _env("PNR_SPEC_BATCH_TARGET_DIR", dotenv_values, str(runtime_base_dir)),
                project_root=project_root,
            ),
            prompt_file=prompt_file,
            pnr_template=_resolve_path(
                _env("PNR_TEMPLATE_FILE", dotenv_values, str(templates_dir / "template.docx")),
                project_root=project_root,
            ),
            pmi_template=_resolve_path(
                _env("PNR_PMI_TEMPLATE_FILE", dotenv_values, str(templates_dir / "template_pmi.docx")),
                project_root=project_root,
            ),
            schema_json=json.dumps(JSON_SCHEMA, ensure_ascii=False, indent=2),
            service=_env("PNR_LLM_SERVICE", dotenv_values, "gemini"),
            model=_env("PNR_LLM_MODEL", dotenv_values, "gemini-flash-latest"),
            ollama_host=_env("OLLAMA_HOST", dotenv_values, "http://localhost:11434"),
            ollama_model=_env("OLLAMA_MODEL", dotenv_values, "qwen3:8b"),
            ollama_token=_env("OLLAMA_TOKEN", dotenv_values, ""),
            cable_llm_service=_env("PNR_CABLE_LLM_SERVICE", dotenv_values, "ollama"),
            gemini_api_key=gemini_api_key,
            gemini_api_keys=gemini_api_keys,
            gemini_model=_env("GEMINI_MODEL", dotenv_values, "gemini-3-flash-preview"),
            openrouter_api_key=_env("OPENROUTER_API_KEY", dotenv_values, ""),
            openrouter_base_url=_env("OPENROUTER_BASE_URL", dotenv_values, "https://openrouter.ai/api/v1"),
            openrouter_models={
                "qwen3-coder": "qwen/qwen3-coder",
                "qwen3-235b": "qwen/qwen3-235b-a22b",
                "qwen2.5-72b": "qwen/qwen2.5-72b-instruct",
                "llama3.1-70b": "meta-llama/llama-3.1-70b-instruct",
                "best": "openrouter/elephant-alpha",
            },
            debug_mode=_env_bool("PNR_DEBUG_MODE", dotenv_values, True),
            initial_delay_sec=_env_int("PNR_INITIAL_DELAY_SEC", dotenv_values, 1),
            per_file_delay_sec=_env_int("PNR_PER_FILE_DELAY_SEC", dotenv_values, 200),
            use_llm=_env_bool("PNR_USE_LLM", dotenv_values, False),
        )
        config.normalize()
        return config

    def normalize(self) -> None:
        if self.gemini_api_keys:
            return
        if self.gemini_api_key:
            self.gemini_api_keys = [k.strip() for k in self.gemini_api_key.split(",") if k.strip()]

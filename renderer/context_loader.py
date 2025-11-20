# renderer/context_loader.py
import json
from pathlib import Path


def load_json(path: Path) -> dict:
    """Загружает validated.json в виде dict."""
    if not path.exists():
        raise FileNotFoundError(f"JSON not found: {path}")

    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

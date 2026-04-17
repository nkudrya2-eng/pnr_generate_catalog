import google.generativeai as genai
import sys
from pathlib import Path

# Добавляем корень проекта в sys.path, чтобы импортировать Config
sys.path.append(str(Path(__file__).resolve().parent.parent))

from config import Config

def list_models():
    cfg = Config.load()
    cfg.normalize()
    
    if not cfg.gemini_api_keys:
        print("No Gemini API keys found in config.")
        return

    # Используем первый ключ для проверки
    api_key = cfg.gemini_api_keys[0]
    genai.configure(api_key=api_key)

    print(f"Listing models using key: {api_key[:5]}...{api_key[-5:]}")
    print("-" * 60)
    print(f"{'Name':<40} | {'Supported Generation Methods'}")
    print("-" * 60)

    try:
        for m in genai.list_models():
            methods = m.supported_generation_methods
            print(f"{m.name:<40} | {methods}")
    except Exception as e:
        print(f"Error listing models: {e}")

if __name__ == "__main__":
    list_models()

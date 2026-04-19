from google import genai
from google.genai import types
import time

from config import Config


def check_keys_new_sdk(keys):
    for i, key in enumerate(keys, 1):
        print(f"\n{'=' * 40}")
        print(f" ПРОВЕРКА КЛЮЧА №{i} (Новый SDK)")
        print(f"{'=' * 40}")

        try:
            # Инициализация нового клиента
            client = genai.Client(api_key=key)

            # Получаем список моделей
            # В новом SDK метод называется models.list()
            available_models = list(client.models.list())

            print(f"{'ID Модели':<35} | {'Статус':<15} | {'Результат'}")
            print("-" * 80)

            for model in available_models:
                # Нам нужны только модели Gemini
                if "gemini" in model.name:
                    try:
                        # Пробуем отправить запрос
                        response = client.models.generate_content(
                            model=model.name,
                            contents="Hi",
                            config=types.GenerateContentConfig(max_output_tokens=2)
                        )
                        print(f"{model.name:<35} | OK            | Готова")
                    except Exception as e:
                        err = str(e).lower()
                        if "429" in err:
                            status = "LIMIT (429)"
                        elif "404" in err:
                            status = "NOT FOUND"
                        elif "403" in err:
                            status = "FORBIDDEN"
                        else:
                            status = "ERROR"
                        print(f"{model.name:<35} | {status:<15} | {str(e)[:30]}")

                    time.sleep(0.5)  # Пауза, чтобы Google не ругался

        except Exception as e:
            print(f"[!] Ошибка клиента для ключа №{i}: {e}")


if __name__ == "__main__":
    cfg = Config.load()
    check_keys_new_sdk(cfg.gemini_api_keys or [])

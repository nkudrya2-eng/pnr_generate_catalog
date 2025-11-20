import re

class JsonExtractor:
    @staticmethod
    def try_extract_json(text: str):
        match = re.search(r"\{.*\}", text, flags=re.DOTALL)
        return match.group(0) if match else None

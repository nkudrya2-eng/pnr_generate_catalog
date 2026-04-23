from pathlib import Path
from typing import Dict, List
from loguru import logger

try:
    from pypdf import PdfReader
except ImportError:
    logger.error("pypdf not installed. Run: pip install pypdf")
    PdfReader = None


class PdfSectionExtractor:
    """
    Разбивает PDF на логические секции (Спецификация, Кабельный журнал)
    на основе поиска ключевых слов в тексте страниц.
    """

    MARKERS = {
        "spec": ["спецификация оборудования", "спецификация материалов", "ведомость оборудования"],
        "cables": ["кабельный журнал", "таблица соединений"]
    }

    def __init__(self, pdf_path: Path):
        self.pdf_path = pdf_path
        self.reader = PdfReader(pdf_path) if PdfReader else None
        self.total_pages = len(self.reader.pages) if self.reader else 0

    def extract_sections(self) -> Dict[str, List[str]]:
        """
        Возвращает словарь:
        {
            "spec": ["текст стр 1", "текст стр 2"...],
            "cables": ["текст стр 5", "текст стр 6"...]
        }
        """
        if not self.reader:
            return {}

        sections = {
            "spec": [],
            "cables": []
        }

        logger.info(f"Анализ PDF ({self.total_pages} стр): {self.pdf_path.name}")

        spec_start_idx = -1
        cable_start_idx = -1

        # 1. Поиск начал разделов (сканируем весь документ)
        for i, page in enumerate(self.reader.pages):
            text = page.extract_text() or ""
            text_lower = text.lower()

            # Ищем Спецификацию (если еще не нашли)
            if spec_start_idx == -1:
                for marker in self.MARKERS["spec"]:
                    if marker in text_lower:
                        spec_start_idx = i
                        logger.info(f"Found Spec start at page {i + 1}")
                        break
            
            # Ищем Кабельный журнал (если еще не нашли)
            if cable_start_idx == -1:
                for marker in self.MARKERS["cables"]:
                    if marker in text_lower:
                        cable_start_idx = i
                        logger.info(f"Found Cables start at page {i + 1}")
                        break

        # 2. Извлечение Спецификации (от маркера до конца)
        if spec_start_idx != -1:
            for i in range(spec_start_idx, self.total_pages):
                text = self.reader.pages[i].extract_text() or ""
                sections["spec"].append(f"--- Страница {i+1} ---\n{text}")

        # 3. Извлечение Кабельного журнала (от маркера до начала спецификации)
        if cable_start_idx != -1:
            # Если спецификация найдена и она идет ПОСЛЕ кабельного, то читаем до нее.
            # Иначе читаем до конца (или до какого-то предела).
            end_idx = self.total_pages
            if spec_start_idx != -1 and spec_start_idx > cable_start_idx:
                end_idx = spec_start_idx
            
            for i in range(cable_start_idx, end_idx):
                text = self.reader.pages[i].extract_text() or ""
                sections["cables"].append(f"--- Страница {i+1} ---\n{text}")

        logger.info(f"Найдено страниц: Спецификация={len(sections['spec'])}, Кабельный={len(sections['cables'])}")
        return sections

    def get_full_text(self, section: str) -> str:
        return "\n".join(self.extract_sections().get(section, []))
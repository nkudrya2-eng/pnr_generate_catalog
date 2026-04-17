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

        current_section = None
        
        logger.info(f"Анализ PDF ({self.total_pages} стр): {self.pdf_path.name}")

        for i, page in enumerate(self.reader.pages):
            text = page.extract_text() or ""
            text_lower = text.lower()

            # Определение начала секции
            # Приоритет: если нашли маркер, переключаемся
            found_new_section = False
            
            for marker in self.MARKERS["cables"]:
                if marker in text_lower:
                    current_section = "cables"
                    found_new_section = True
                    break
            
            if not found_new_section:
                for marker in self.MARKERS["spec"]:
                    if marker in text_lower:
                        current_section = "spec"
                        break

            # Сохранение текста (пропускаем титульники и содержание, если секция не определена)
            if current_section:
                # Добавляем номер страницы для отладки в LLM
                page_content = f"--- Страница {i+1} ---\n{text}"
                sections[current_section].append(page_content)

        logger.info(f"Найдено страниц: Спецификация={len(sections['spec'])}, Кабельный={len(sections['cables'])}")
        return sections

    def get_full_text(self, section: str) -> str:
        return "\n".join(self.extract_sections().get(section, []))
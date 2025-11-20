# extractor/excel.py
from pathlib import Path
from openpyxl import load_workbook
from loguru import logger


class ExcelTextExtractor:
    """Извлекает текст из XLSX-файла."""

    def extract(self, path: Path) -> dict[str, list[str]]:
        try:
            wb = load_workbook(
                filename=str(path),
                data_only=True,
                read_only=True,
                keep_links=False
            )
        except Exception as e:
            logger.warning(f"Ошибка открытия {path.name}: {e}")
            return {}

        result: dict[str, list[str]] = {}

        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            lines = []

            for row in ws.iter_rows(values_only=True):
                parts = [str(c).strip() for c in row if c not in (None, "")]
                if parts:
                    lines.append(" ".join(parts))

            if lines:
                result[sheet_name] = lines

        wb.close()
        return result

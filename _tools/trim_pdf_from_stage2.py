"""Trim PDFs in place, keeping pages starting from the first page that contains '2 этап'."""
from __future__ import annotations

import json
import sys
from pathlib import Path

try:
    import pdfplumber
except ImportError as exc:  # pragma: no cover
    raise RuntimeError("pdfplumber не установлен. Установи пакет: pip install pdfplumber") from exc

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:
    PdfReader = None
    PdfWriter = None


USE_RUN_SETTINGS = True
RUN_SOURCE_DIR = Path(r"c:\temp\3\pdf")
RUN_REPORT_JSON = RUN_SOURCE_DIR / "_trim_report.json"
RUN_MARKER = "2 этап"
RUN_REQUIRED_TEXT = "Наименование и техническая характеристика"
RUN_RECURSIVE = True


def normalize_text(text: str) -> str:
    return " ".join((text or "").lower().split())


def find_first_marker_page(
    pdf_path: Path,
    marker: str,
    required_text: str,
) -> tuple[int | None, list[dict[str, str | int]]]:
    marker_norm = normalize_text(marker)
    required_norm = normalize_text(required_text)
    page_debug: list[dict[str, str | int]] = []

    with pdfplumber.open(pdf_path) as pdf:
        for index, page in enumerate(pdf.pages):
            page_text = page.extract_text() or ""
            page_norm = normalize_text(page_text)
            has_marker = marker_norm in page_norm
            has_required = required_norm in page_norm
            page_debug.append(
                {
                    "page_number": index + 1,
                    "chars": len(page_text),
                    "contains_marker": has_marker,
                    "contains_required_text": has_required,
                }
            )
            if has_marker and has_required:
                return index, page_debug

    return None, page_debug


def trim_pdf_file(
    pdf_path: Path,
    source_root: Path,
    marker: str,
    required_text: str,
) -> dict:
    relative_path = pdf_path.relative_to(source_root)

    marker_page_index, page_debug = find_first_marker_page(pdf_path, marker, required_text)
    result = {
        "source_pdf": str(pdf_path),
        "relative_path": str(relative_path),
        "output_pdf": str(pdf_path),
        "marker": marker,
        "required_text": required_text,
        "marker_found": marker_page_index is not None,
        "marker_page": marker_page_index + 1 if marker_page_index is not None else None,
        "kept_from_page": marker_page_index + 1 if marker_page_index is not None else None,
        "status": "",
        "page_debug": page_debug,
    }

    if marker_page_index is None:
        pdf_path.unlink(missing_ok=True)
        result["status"] = "deleted_no_marker"
        return result

    if PdfReader is None or PdfWriter is None:
        raise RuntimeError("pypdf не установлен. Установи пакет: pip install pypdf")

    reader = PdfReader(str(pdf_path))
    writer = PdfWriter()
    for page_index in range(marker_page_index, len(reader.pages)):
        writer.add_page(reader.pages[page_index])

    temp_path = pdf_path.with_name(f"{pdf_path.stem}.tmp{pdf_path.suffix}")
    with temp_path.open("wb") as fh:
        writer.write(fh)
    temp_path.replace(pdf_path)

    result["status"] = "trimmed"
    result["kept_pages"] = len(reader.pages) - marker_page_index
    return result


def collect_pdf_files(source_dir: Path, recursive: bool) -> list[Path]:
    pattern = "**/*.pdf" if recursive else "*.pdf"
    return sorted(path for path in source_dir.glob(pattern) if path.is_file())


def main() -> None:
    source_dir = RUN_SOURCE_DIR
    report_json = RUN_REPORT_JSON
    marker = RUN_MARKER
    required_text = RUN_REQUIRED_TEXT
    recursive = RUN_RECURSIVE

    if not source_dir.exists():
        raise FileNotFoundError(f"Папка не найдена: {source_dir}")

    pdf_files = collect_pdf_files(source_dir, recursive)
    results: list[dict] = []

    for pdf_path in pdf_files:
        try:
            result = trim_pdf_file(pdf_path, source_dir, marker, required_text)
            results.append(result)
            print(f"[{result['status']}] {pdf_path.name}")
        except Exception as exc:
            results.append(
                {
                    "source_pdf": str(pdf_path),
                    "relative_path": str(pdf_path.relative_to(source_dir)),
                    "marker": marker,
                    "required_text": required_text,
                    "status": "error",
                    "error": str(exc),
                }
            )
            print(f"[error] {pdf_path.name}: {exc}")

    source_dir.mkdir(parents=True, exist_ok=True)
    report_json.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    trimmed_count = sum(1 for item in results if item.get("status") == "trimmed")
    deleted_count = sum(1 for item in results if item.get("status") == "deleted_no_marker")
    error_count = sum(1 for item in results if item.get("status") == "error")

    print(f"[OK] Всего PDF: {len(results)}")
    print(f"[OK] Обрезано: {trimmed_count}")
    print(f"[OK] Удалено без маркера: {deleted_count}")
    print(f"[OK] Ошибок: {error_count}")
    print(f"[OK] Отчет: {report_json}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"❌ {exc}")
        sys.exit(1)

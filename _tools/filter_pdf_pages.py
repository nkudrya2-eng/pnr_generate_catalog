import sys
from pathlib import Path

# Проверка наличия библиотеки pypdf
try:
    from pypdf import PdfReader, PdfWriter
except ImportError:
    print("❌ Ошибка: Библиотека pypdf не найдена.")
    print("Пожалуйста, установите её командой: pip install pypdf")
    sys.exit(1)

# Путь к папке с документами
TARGET_DIR = Path(r"c:\Users\n.kudrya\Documents\Работа\Ермаковский\КСБ\2026-02-09 (отправка полного комплекта)")
SEARCH_PHRASE = "Кабельный журнал"


def filter_pdf_file(file_path: Path):
    print(f"--- Обработка: {file_path.name} ---")

    try:
        reader = PdfReader(file_path)
        writer = PdfWriter()
        pages_kept = 0
        total_pages = len(reader.pages)

        for page in reader.pages:
            text = page.extract_text()
            # Проверяем наличие фразы (регистрозависимо или нет — здесь ищем точное совпадение)
            if text and SEARCH_PHRASE in text:
                writer.add_page(page)
                pages_kept += 1

        if pages_kept == 0:
            print(f"  ⚠️ Фраза '{SEARCH_PHRASE}' не найдена. Файл пропущен.")
            return

        if pages_kept == total_pages:
            print(f"  ℹ️ Все страницы содержат искомую фразу. Копия не создавалась.")
            return

        # Сохраняем в новый файл, чтобы не повредить оригинал
        output_path = file_path.with_name(f"{file_path.stem}_filtered.pdf")
        
        with open(output_path, "wb") as f:
            writer.write(f)

        print(f"  ✅ Сохранено страниц: {pages_kept} из {total_pages}. Файл: {output_path.name}")

    except Exception as e:
        print(f"  ❌ Ошибка при чтении файла: {e}")


def main():
    if not TARGET_DIR.exists():
        print(f"❌ Папка не найдена: {TARGET_DIR}")
        return

    pdf_files = list(TARGET_DIR.glob("*.pdf"))
    print(f"Найдено PDF файлов: {len(pdf_files)}")

    for pdf in pdf_files:
        if "_filtered" in pdf.name:  # Пропускаем уже обработанные файлы
            continue
        filter_pdf_file(pdf)

if __name__ == "__main__":
    main()
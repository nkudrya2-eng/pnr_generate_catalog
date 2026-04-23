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
START_MARKER = "Кабельный журнал"
END_MARKER = "Cпецификация оборудования"


def filter_pdf_file(file_path: Path):
    print(f"--- Обработка: {file_path.name} ---")

    try:
        reader = PdfReader(file_path)
        writer = PdfWriter()
        total_pages = len(reader.pages)

        start_idx = -1
        end_idx = -1

        # 1. Ищем начало: "Кабельный журнал" (пропускаем первую страницу)
        for i in range(1, total_pages):
            text = reader.pages[i].extract_text() or ""
            if START_MARKER in text:
                start_idx = i
                break
        
        if start_idx == -1:
            print(f"  ⚠️ Маркер начала '{START_MARKER}' не найден.")
            return

        # 2. Ищем конец: "Спецификация материалов" (удаляем её и всё после)
        for i in range(start_idx, total_pages):
            text = reader.pages[i].extract_text() or ""
            if END_MARKER in text:
                end_idx = i
                break
        
        # Если конец не найден, берем до конца файла
        if end_idx == -1:
            end_idx = total_pages

        pages_kept = 0
        for i in range(start_idx, end_idx):
            writer.add_page(reader.pages[i])
            pages_kept += 1

        # Сохраняем в новый файл, чтобы не повредить оригинал
        output_path = file_path.with_name(f"{file_path.stem}_filtered.pdf")
        
        with open(output_path, "wb") as f:
            writer.write(f)

        print(f"  ✅ Сохранено страниц: {pages_kept}. Диапазон: {start_idx+1}-{end_idx}. Файл: {output_path.name}")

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
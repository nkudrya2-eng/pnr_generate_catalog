# renderer/postprocess.py
import time
from pathlib import Path

def update_fields_and_save_pdf(docx_path: Path, pdf_path: Path):
    """
    Обновляет поля Word и конвертирует DOCX → PDF через Win32 Word API.
    Работает ТОЛЬКО на Windows.
    """
    import win32com.client

    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    word.DisplayAlerts = 0

    try:
        doc = word.Documents.Open(str(docx_path.resolve()))

        # Обновление всех полей
        doc.Fields.Update()

        # Сохранение PDF
        doc.SaveAs(str(pdf_path.resolve()), FileFormat=17)  # 17 = wdFormatPDF

        doc.Close()
    except Exception as e:
        print(f"[ERROR] При конвертации {docx_path.name}: {e}")
    finally:
        word.Quit()
        # иногда win32com успевает не освободить процесс → задержка
        time.sleep(0.5)

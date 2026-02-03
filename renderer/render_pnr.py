"""Render DOCX/PDF PNR (and optional PMI) from validated JSON."""

from pathlib import Path
from docxtpl import DocxTemplate
from docx import Document
import time

from renderer.config import config
from renderer.context_builder import build_context
from renderer.fill_tables.fill_equipment_3_1 import fill_equipment_3_1
from renderer.fill_tables.fill_calc_4_1 import fill_calc_4_1
from renderer.fill_tables.fill_ferp_4_2 import fill_table_ferp_4_2 as fill_ferp_4_2
from renderer.fill_tables.fill_cable_sections import fill_cable_tracks
from renderer.fill_tables.fill_checklist import fill_cable_journal as fill_checklist
from renderer.json_fixer import load_fixed_json
from renderer.postprocess import update_fields_and_save_pdf
from renderer.fill_tables.fill_cable_journal_basic import fill_cable_journal_basic
from renderer.fill_tables.fill_optical_fibers import fill_optical_fibers


def render_pnr_for_object(object_dir: Path):
    """Generates PNR/PMI documents for a single object output directory."""
    json_path = object_dir / "validated_merged.json"
    if not json_path.exists():
        json_path = object_dir / "validated.json"

    data = load_fixed_json(json_path)

    ctx = build_context(data)

    # ===========================================================
    # 1) Рендер ПНР (docxtpl)
    # ===========================================================
    tpl = DocxTemplate(config.pnr_template)
    tpl.render(ctx)

    temp_docx = object_dir / "temp_rendered.docx"
    tpl.save(temp_docx)

    # ===========================================================
    # 2) python-docx вставляет таблицы
    # ===========================================================
    doc = Document(temp_docx)

    fill_equipment_3_1(doc, data)
    fill_calc_4_1(doc, data)
    fill_ferp_4_2(doc, data)
    fill_cable_tracks(doc, data)
    fill_optical_fibers(doc, data)
    fill_cable_journal_basic(doc, data)
    fill_checklist(doc, data)

    # итоговый DOCX ПНР
    folder_name = object_dir.name
    out_pnr_docx = object_dir / f"{folder_name}-ПНР.docx"
    doc.save(out_pnr_docx)

    print(f"[OK] PNR DOCX saved → {out_pnr_docx}")

    # ===========================================================
    # 3) PDF ПНР (с обновлением полей)
    # ===========================================================
    pdf_path = object_dir / f"{folder_name}-ПНР.pdf"
    update_fields_and_save_pdf(out_pnr_docx, pdf_path)

    print(f"[OK] PNR PDF saved → {pdf_path}")

    # удалить временный файл
    try:
        temp_docx.unlink()
    except:
        pass

    # ===========================================================
    # 4) Рендер ПМИ (PMI): только плейсхолдеры, без таблиц, без PDF
    # ===========================================================
    if config.pmi_template:
        tpl_pmi = DocxTemplate(config.pmi_template)
        tpl_pmi.render(ctx)

        out_pmi = object_dir / f"{folder_name}-ПМИ.docx"
        tpl_pmi.save(out_pmi)

        print(f"[OK] PMI DOCX saved → {out_pmi}")
    else:
        print("[WARN] config.pmi_template не задан → PMI не создан.")

    return pdf_path

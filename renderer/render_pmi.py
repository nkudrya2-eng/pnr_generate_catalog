# renderer/render_pnr.py
from pathlib import Path
from docx import Document
import json

from renderer.config import config
from renderer.context_builder import build_context
from renderer.replacements import replace_placeholders

from renderer.fill_tables.fill_equipment_3_1 import fill_equipment_3_1
from renderer.fill_tables.fill_calc_4_1 import fill_calc_4_1
from renderer.fill_tables.fill_ferp_4_2 import fill_table_ferp_4_2 as fill_ferp_4_2
from renderer.fill_tables.fill_cable_sections import fill_cable_sections


def render_pnr_for_object(object_dir: Path):
    """
    object_dir = Output/<имя файла>
    внутри лежит validated.json
    """
    json_path = object_dir / config.json_name
    if not json_path.exists():
        raise FileNotFoundError(f"JSON {json_path} not found")

    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # load template
    template_path = config.pnr_template
    doc = Document(config.pmi_template)

    # replace placeholders
    ctx = build_context(data)
    replace_placeholders(doc, ctx)

    # fill tables
    fill_equipment_3_1(doc, data)
    fill_calc_4_1(doc, data)
    fill_ferp_4_2(doc, data)
    fill_cable_sections(doc, data)

    # output path
    out_path = object_dir / config.pnr_output_name
    doc.save(out_path)

    print(f"[OK] PNR generated → {out_path}")
    return out_path

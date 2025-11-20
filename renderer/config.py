# renderer/config.py
from pathlib import Path
from dataclasses import dataclass


@dataclass
class RendererConfig:
    # где лежат JSON
    base_output_dir: Path = Path(r"c:/temp/2/Output")

    # пути к шаблонам
    pnr_template: Path = Path(r"c:/temp/2/templates/template.docx")
    pmi_template: Path = Path(r"c:/temp/2/templates/template_pmi.docx")

    # имя json
    json_name: str = "validated.json"

    # имя итоговых документов
    pnr_output_name: str = "PNR2.docx"
    pmi_output_name: str = "PMI.docx"


config = RendererConfig()

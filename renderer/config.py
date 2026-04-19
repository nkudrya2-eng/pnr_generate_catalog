from dataclasses import dataclass
from pathlib import Path

from config import Config


@dataclass
class RendererConfig:
    base_output_dir: Path
    pnr_template: Path
    pmi_template: Path
    json_name: str = "validated.json"
    pnr_output_name: str = "PNR2.docx"
    pmi_output_name: str = "PMI.docx"


_app_config = Config.load()
config = RendererConfig(
    base_output_dir=_app_config.output_dir,
    pnr_template=_app_config.pnr_template,
    pmi_template=_app_config.pmi_template,
)

"""Legacy processing pipeline (kept for reference, not used by main.py)."""

from pathlib import Path
from extractor.excel import ExcelTextExtractor
from extractor.json_finder import JsonExtractor
from prompt.builder import PromptBuilder
from llm.factory import create_llm_client

class ExcelProcessor:
    """Minimal XLSX -> LLM -> validated.json pipeline."""

    def __init__(self, config):
        self.c = config
        self.c.output_dir.mkdir(exist_ok=True, parents=True)

        self.extractor = ExcelTextExtractor()
        self.prompt_builder = PromptBuilder(self.c.prompt_file, self.c.schema)
        self.client = create_llm_client(self.c)

    def run(self):
        xlsx_files = list(self.c.base_dir.glob("*.xlsx"))
        for file in xlsx_files:
            self._process_file(file)

    def _process_file(self, xlsx_path: Path):
        text = self.extractor.extract(xlsx_path)
        if not text:
            return

        prompt = self.prompt_builder.build_prompt(text, xlsx_path.name)
        raw_response = self.client.generate(prompt)

        json_str = JsonExtractor.try_extract_json(raw_response)
        out_dir = self.c.output_dir / xlsx_path.stem
        out_dir.mkdir(exist_ok=True, parents=True)

        if json_str:
            (out_dir / "validated.json").write_text(json_str, encoding="utf-8")
        else:
            (out_dir / "raw_error.txt").write_text(raw_response, encoding="utf-8")

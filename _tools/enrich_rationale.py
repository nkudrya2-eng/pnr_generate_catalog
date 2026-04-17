import json
import sys
from pathlib import Path
from loguru import logger

# Add project root to sys.path
sys.path.append(str(Path(__file__).resolve().parent.parent))

from config import Config
from llm.gemini_client_2 import GeminiLLM
from extractor.json_utils import JsonFinder

# Configuration for the "Smart" model
SMART_MODEL = "gemini-1.5-pro"  # Or "gemini-1.5-pro-latest"

def load_json(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path: Path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

def enrich_rationale_for_folder(folder_path: Path):
    folder_path = Path(folder_path)
    json_path = folder_path / "validated.json"
    text_path = folder_path / "full_text.txt"

    if not json_path.exists():
        logger.error(f"JSON not found: {json_path}")
        return
    
    if not text_path.exists():
        logger.warning(f"Full text not found: {text_path}. Rationale might be generic.")
        full_text = ""
    else:
        full_text = text_path.read_text(encoding="utf-8")

    data = load_json(json_path)
    
    # Extract the table we want to improve
    calc_table = data.get("tables", {}).get("calc_4_1", [])
    if not calc_table:
        logger.warning("Table 'calc_4_1' is empty or missing.")
        return

    # Prepare the prompt
    items_preview = []
    for row in calc_table:
        items_preview.append({
            "n": row.get("n"),
            "item": row.get("item"),
            "qty": row.get("qty")
        })

    prompt = f"""
You are an expert Cost Engineer (Сметчик).
Your task is to update the "rationale" (обоснование) field for the equipment list based on the Project Documentation provided below.

CURRENT STATUS:
The current "rationale" is generic ("По проектным данным"). 
You need to replace it with a specific reason derived from the text.

RULES:
1. Analyze the "Project Documentation" to find where and why each item is used.
2. If the text mentions specific locations (e.g., "for Server Room", "Cabinet 1"), use that.
3. If the quantity is calculated (e.g., "2 cameras per floor * 5 floors"), explain it.
4. If the item is a spare part, write "ЗиП".
5. If no specific context is found, write "Согласно спецификации оборудования".
6. Return a JSON list of objects with "n" and "rationale".

PROJECT DOCUMENTATION:
{full_text[:30000]}  # Limit context if too large

EQUIPMENT LIST:
{json.dumps(items_preview, ensure_ascii=False, indent=2)}

RESPONSE FORMAT (JSON ONLY):
[
  {{ "n": 1, "rationale": "Для установки в помещении серверной (поз. 1.1)" }},
  {{ "n": 2, "rationale": "Резерв (ЗиП 10%)" }}
]
"""

    # Initialize LLM
    cfg = Config.load()
    cfg.normalize()
    
    if not cfg.gemini_api_keys:
        logger.error("No API keys found.")
        return

    logger.info(f"Sending request to {SMART_MODEL} to enrich rationales...")
    
    # Initialize specific client for the PRO model
    llm = GeminiLLM(
        model=SMART_MODEL,
        api_keys=cfg.gemini_api_keys,
        system_instruction="You are a helpful JSON data processor."
    )

    response_text = llm.generate(prompt)
    
    # Parse response
    extracted_json = JsonFinder.extract_first_json(response_text)
    if not extracted_json:
        logger.error("Failed to extract JSON from LLM response.")
        logger.debug(f"Raw response: {response_text}")
        return

    try:
        updates = json.loads(extracted_json)
    except json.JSONDecodeError:
        logger.error("Invalid JSON received.")
        return

    # Apply updates
    updates_map = {u["n"]: u["rationale"] for u in updates if "n" in u and "rationale" in u}
    
    updated_count = 0
    for row in calc_table:
        n = row.get("n")
        if n in updates_map:
            row["rationale"] = updates_map[n]
            updated_count += 1

    # Save back
    data["tables"]["calc_4_1"] = calc_table
    save_json(json_path, data)
    logger.info(f"Successfully updated {updated_count} items in {json_path}")

if __name__ == "__main__":
    # Example usage: python _tools/enrich_rationale.py "c:/temp/2/Output/YourFolder"
    # If no argument, try a default path for testing
    if len(sys.argv) > 1:
        target_dir = Path(sys.argv[1])
        enrich_rationale_for_folder(target_dir)
    else:
        # Fallback for testing inside IDE
        test_dir = Path(r"c:\temp\2\Output\2023-02-01-КСБ") # Change this to your actual test folder
        if test_dir.exists():
            enrich_rationale_for_folder(test_dir)
        else:
            print(f"Please provide a folder path. Example: python _tools/enrich_rationale.py c:/path/to/output/folder")

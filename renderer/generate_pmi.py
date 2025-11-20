# generate_pmi.py
from pathlib import Path
from renderer.config import config
from renderer.render_pmi import render_pmi_for_object

def main():
    for object_dir in config.base_output_dir.iterdir():
        if not object_dir.is_dir():
            continue
        json_path = object_dir / config.json_name
        if json_path.exists():
            print(f"\n=== PMI for {object_dir.name} ===")
            render_pmi_for_object(object_dir)

if __name__ == "__main__":
    main()

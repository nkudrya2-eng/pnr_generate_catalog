"""Rebuild report.xlsx from existing Output folders."""
from __future__ import annotations

import json
import zipfile
from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET


USE_RUN_SETTINGS = True
RUN_OUTPUT_DIR = Path(r"c:\temp\3\Output")
RUN_REPORT_PATH = RUN_OUTPUT_DIR / "report.xlsx"
RUN_JOURNAL_JSONL = RUN_OUTPUT_DIR / "_journal" / "pipeline_runs.jsonl"
RUN_PREVIEW_JSON = RUN_OUTPUT_DIR / "_journal" / "report_rebuild_preview.json"

XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
ET.register_namespace("", XLSX_NS)


def _xlsx_tag(local_name: str) -> str:
    return f"{{{XLSX_NS}}}{local_name}"


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def extract_first_json(text: str) -> str | None:
    if not text:
        return None
    decoder = json.JSONDecoder()
    starts: list[int] = []
    obj_pos = text.find("{")
    arr_pos = text.find("[")
    if obj_pos != -1:
        starts.append(obj_pos)
    if arr_pos != -1:
        starts.append(arr_pos)
    for start in sorted(starts):
        try:
            _, end = decoder.raw_decode(text[start:])
            return text[start:start + end]
        except json.JSONDecodeError:
            continue
    return None


def load_json_robust(path: Path) -> dict:
    raw = path.read_text(encoding="utf-8")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        extracted = extract_first_json(raw)
        if not extracted:
            raise
        data = json.loads(extracted)
    if not isinstance(data, dict):
        raise ValueError(f"{path} does not contain a JSON object")
    return data


def choose_validated_path(project_dir: Path) -> Path | None:
    merged = project_dir / "validated_merged.json"
    basic = project_dir / "validated.json"
    if merged.exists():
        return merged
    if basic.exists():
        return basic
    return None


def load_source_file_map(journal_jsonl: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    if not journal_jsonl.exists():
        return mapping
    for line in journal_jsonl.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        output_dir = str(entry.get("output_dir") or "").strip()
        source_file = str(entry.get("source_file") or "").strip()
        project = str(entry.get("project") or "").strip()
        if output_dir and source_file:
            mapping[Path(output_dir).name] = Path(source_file).name
        elif project and source_file:
            mapping[project] = Path(source_file).name
    return mapping


def build_report_record(project_dir: Path, validated_data: dict, source_name_map: dict[str, str]) -> dict[str, str | int]:
    project = validated_data.get("project") or {}
    tables = validated_data.get("tables") or {}
    calc_rows = tables.get("calc_4_1") or []
    channels = sum(_safe_int(row.get("ki")) + _safe_int(row.get("ku")) for row in calc_rows if isinstance(row, dict))
    validated_path = choose_validated_path(project_dir)
    source_filename = source_name_map.get(project_dir.name) or f"{project_dir.name}.pdf"
    report_date = (
        datetime.fromtimestamp(validated_path.stat().st_mtime).strftime("%d.%m.%Y")
        if validated_path and validated_path.exists()
        else datetime.now().strftime("%d.%m.%Y")
    )
    return {
        "filename": source_filename,
        "object": str(project.get("site_title") or "").strip(),
        "date": report_date,
        "title": str(project.get("project_title") or "").strip(),
        "channels": channels,
    }


def _make_inline_string_cell(ref: str, value: str) -> ET.Element:
    cell = ET.Element(_xlsx_tag("c"), {"r": ref, "t": "inlineStr"})
    inline = ET.SubElement(cell, _xlsx_tag("is"))
    text_node = ET.SubElement(inline, _xlsx_tag("t"))
    text_node.text = value
    return cell


def _make_number_cell(ref: str, value: int) -> ET.Element:
    cell = ET.Element(_xlsx_tag("c"), {"r": ref})
    value_node = ET.SubElement(cell, _xlsx_tag("v"))
    value_node.text = str(value)
    return cell


def _read_xlsx_cell_value(cell: ET.Element) -> str:
    cell_type = cell.get("t")
    if cell_type == "inlineStr":
        text_parts = [node.text or "" for node in cell.iterfind(f".//{_xlsx_tag('t')}")]
        return "".join(text_parts)
    value_node = cell.find(_xlsx_tag("v"))
    return (value_node.text or "") if value_node is not None else ""


def load_existing_records(report_path: Path) -> list[dict[str, str | int]]:
    if not report_path.exists():
        return []

    with zipfile.ZipFile(report_path, "r") as workbook_zip:
        if "xl/worksheets/sheet1.xml" not in workbook_zip.namelist():
            return []
        sheet_root = ET.fromstring(workbook_zip.read("xl/worksheets/sheet1.xml"))

    sheet_data = sheet_root.find(_xlsx_tag("sheetData"))
    if sheet_data is None:
        return []

    records: list[dict[str, str | int]] = []
    for row in sheet_data.findall(_xlsx_tag("row")):
        row_number = _safe_int(row.get("r"), 0)
        if row_number <= 1:
            continue

        values: dict[str, str] = {}
        for cell in row.findall(_xlsx_tag("c")):
            cell_ref = cell.get("r", "")
            if not cell_ref:
                continue
            column = "".join(ch for ch in cell_ref if ch.isalpha())
            values[column] = _read_xlsx_cell_value(cell)

        filename = values.get("A", "").strip()
        if not filename:
            continue

        records.append(
            {
                "filename": filename,
                "object": values.get("B", "").strip(),
                "date": values.get("C", "").strip(),
                "title": values.get("D", "").strip(),
                "channels": _safe_int(values.get("E"), 0),
            }
        )
    return records


def merge_records(
    existing_records: list[dict[str, str | int]],
    rebuilt_records: list[dict[str, str | int]],
) -> list[dict[str, str | int]]:
    merged: list[dict[str, str | int]] = []
    rebuilt_map = {str(record["filename"]): record for record in rebuilt_records}
    used_filenames: set[str] = set()

    for existing in existing_records:
        filename = str(existing["filename"])
        if filename in rebuilt_map:
            merged.append(rebuilt_map[filename])
            used_filenames.add(filename)
        else:
            merged.append(existing)

    for rebuilt in rebuilt_records:
        filename = str(rebuilt["filename"])
        if filename not in used_filenames:
            merged.append(rebuilt)

    return merged


def build_report_workbook_bytes(records: list[dict[str, str | int]]) -> bytes:
    sheet_root = ET.Element(_xlsx_tag("worksheet"))
    ET.SubElement(sheet_root, _xlsx_tag("dimension"), {"ref": f"A1:E{max(1, len(records) + 1)}"})
    sheet_views = ET.SubElement(sheet_root, _xlsx_tag("sheetViews"))
    ET.SubElement(sheet_views, _xlsx_tag("sheetView"), {"workbookViewId": "0"})
    ET.SubElement(sheet_root, _xlsx_tag("sheetFormatPr"), {"defaultRowHeight": "15"})
    sheet_data = ET.SubElement(sheet_root, _xlsx_tag("sheetData"))

    header_row = ET.Element(_xlsx_tag("row"), {"r": "1", "spans": "1:5"})
    header_row.extend(
        [
            _make_inline_string_cell("A1", "Имя файла"),
            _make_inline_string_cell("B1", "Объект"),
            _make_inline_string_cell("C1", "Дата"),
            _make_inline_string_cell("D1", "титул"),
            _make_inline_string_cell("E1", "кол-во каналов"),
        ]
    )
    sheet_data.append(header_row)

    for idx, record in enumerate(records, start=2):
        row = ET.Element(_xlsx_tag("row"), {"r": str(idx), "spans": "1:5"})
        row.extend(
            [
                _make_inline_string_cell(f"A{idx}", str(record["filename"])),
                _make_inline_string_cell(f"B{idx}", str(record["object"])),
                _make_inline_string_cell(f"C{idx}", str(record["date"])),
                _make_inline_string_cell(f"D{idx}", str(record["title"])),
                _make_number_cell(f"E{idx}", int(record["channels"])),
            ]
        )
        sheet_data.append(row)

    return ET.tostring(sheet_root, encoding="utf-8", xml_declaration=True)


def write_report_xlsx(report_path: Path, records: list[dict[str, str | int]]) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)

    workbook_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Sheet1" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>
"""
    workbook_rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>
"""
    root_rels_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>
"""
    content_types_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
  <Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>
  <Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>
</Types>
"""
    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>
  <fills count="1"><fill><patternFill patternType="none"/></fill></fills>
  <borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>
"""
    app_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">
  <Application>PNR Report Rebuilder</Application>
</Properties>
"""
    now_iso = datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ")
    core_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">
  <dc:creator>PNR Report Rebuilder</dc:creator>
  <cp:lastModifiedBy>PNR Report Rebuilder</cp:lastModifiedBy>
  <dcterms:created xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:created>
  <dcterms:modified xsi:type="dcterms:W3CDTF">{now_iso}</dcterms:modified>
</cp:coreProperties>
"""

    sheet_xml = build_report_workbook_bytes(records)
    with zipfile.ZipFile(report_path, "w", compression=zipfile.ZIP_DEFLATED) as workbook_zip:
        workbook_zip.writestr("[Content_Types].xml", content_types_xml)
        workbook_zip.writestr("_rels/.rels", root_rels_xml)
        workbook_zip.writestr("docProps/app.xml", app_xml)
        workbook_zip.writestr("docProps/core.xml", core_xml)
        workbook_zip.writestr("xl/workbook.xml", workbook_xml)
        workbook_zip.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml)
        workbook_zip.writestr("xl/styles.xml", styles_xml)
        workbook_zip.writestr("xl/worksheets/sheet1.xml", sheet_xml)


def collect_records(output_dir: Path, journal_jsonl: Path) -> list[dict[str, str | int]]:
    source_name_map = load_source_file_map(journal_jsonl)
    records: list[dict[str, str | int]] = []

    for project_dir in sorted(output_dir.iterdir(), key=lambda path: path.name.lower()):
        if not project_dir.is_dir() or project_dir.name.startswith("_"):
            continue
        validated_path = choose_validated_path(project_dir)
        if not validated_path:
            continue
        try:
            data = load_json_robust(validated_path)
            records.append(build_report_record(project_dir, data, source_name_map))
        except Exception as exc:
            print(f"[WARN] Skip {project_dir.name}: {exc}")
    return records


def main() -> None:
    output_dir = RUN_OUTPUT_DIR
    report_path = RUN_REPORT_PATH
    journal_jsonl = RUN_JOURNAL_JSONL
    preview_path = RUN_PREVIEW_JSON

    if not output_dir.exists():
        raise FileNotFoundError(f"Output dir not found: {output_dir}")

    rebuilt_records = collect_records(output_dir, journal_jsonl)
    existing_records = load_existing_records(report_path)
    records = merge_records(existing_records, rebuilt_records)
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    preview_path.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    write_report_xlsx(report_path, records)

    print(f"[OK] Existing records: {len(existing_records)}")
    print(f"[OK] Rebuilt records: {len(rebuilt_records)}")
    print(f"[OK] Final records: {len(records)}")
    print(f"[OK] Preview JSON: {preview_path}")
    print(f"[OK] Report XLSX: {report_path}")


if __name__ == "__main__":
    main()

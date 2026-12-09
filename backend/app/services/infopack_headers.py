"""InfoPack header detection and explicit row bounds; no database access."""
from io import BytesIO
from zipfile import ZipFile
import posixpath
import re
import struct
from numbers import Number
from datetime import date, datetime
import xml.etree.ElementTree as ET

import pandas as pd

MAX_HEADER_ROW = 200


def clean(value):
    if value is None or pd.isna(value):
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def norm(value):
    return re.sub(r"[^a-z0-9]", "", clean(value).casefold())


def label(value):
    s = norm(value)
    words = {"no", "uy", "year", "insured", "insuredname", "nameinsured", "policy", "policyno", "polisno", "pla", "plano", "nla", "dol", "dateof", "dateofloss", "loss", "claimno", "lossref", "cob", "class", "currency", "curr", "gross", "grossclaim", "incurred", "outstanding", "amount100", "qs", "qts", "spl", "surplus", "quotashare", "proportionaltreaty", "distributionoflosses", "distributionofloss", "spreading", "remarks", "noofloss", "inamount", "period", "interest", "tsi", "abb", "retention", "grossretention", "xolrec", "layer1", "layer2", "ur", "bppdan", "fac", "shareabb", "ownretention", "fromceding", "dncn", "underwritingyear"}
    return s in words or bool(re.search(r"insured|dateofloss|surplus|quotashare|outstanding|distributionofloss|spreading|amount100|policy.*number|claim.*number|lossreference", s))


def _data_row(values):
    filled = [clean(v) for v in values if clean(v)]
    if not filled:
        return False
    if sum(label(v) for v in filled) >= max(2, len(filled) * .5):
        return False
    numeric = sum(bool(re.fullmatch(r"[-(]?\d[\d,. ]*\)?", v)) for v in filled)
    dated = any(re.search(r"\d{1,4}[-/]\d{1,2}[-/]\d{1,4}|\d{1,2}\s+(?:jan|feb|mar|apr|me[yi]|jun|jul|agu|aug|sep|okt|oct|nov|de[cs])", v, re.I) for v in filled)
    return dated or numeric >= 2 or (numeric >= 1 and any(len(v) > 16 and not label(v) for v in filled))


def merge_ranges(file_bytes, workbook, sheet_name):
    """Zero-based inclusive row/column ranges, preserving actual merge boundaries."""
    book = workbook.book
    if workbook.engine == "xlrd":
        import xlrd
        merged_book = xlrd.open_workbook(file_contents=file_bytes, formatting_info=True, on_demand=True)
        try:
            return [(r1, c1, r2 - 1, c2 - 1) for r1, r2, c1, c2 in merged_book.sheet_by_name(sheet_name).merged_cells if r1 < MAX_HEADER_ROW]
        finally:
            merged_book.release_resources()
    if workbook.engine == "pyxlsb":
        # pyxlsb does not expose merged cells. BrtMergeCell = encoded B0 01.
        index = book.sheets.index(sheet_name) + 1
        with book.get_sheet(index) as sheet:
            reader = sheet._reader
            reader.seek(0)
            result = []
            while True:
                record = reader.read_id()
                if record is None:
                    break
                size = reader.read_len()
                if size is None:
                    break
                payload = reader._fp.read(size)
                if record == 0x01B0 and size == 16:
                    r1, r2, c1, c2 = struct.unpack('<IIII', payload)
                    if r1 < MAX_HEADER_ROW:
                        result.append((r1, c1, r2, c2))
            return result
    if workbook.engine != "openpyxl":
        return []
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    rid = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id'
    from openpyxl.utils.cell import range_boundaries
    with ZipFile(BytesIO(file_bytes)) as archive:
        rels = {e.attrib['Id']: e.attrib['Target'] for e in ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))}
        sheet = next(e for e in ET.fromstring(archive.read('xl/workbook.xml')).findall('m:sheets/m:sheet', ns) if e.attrib['name'] == sheet_name)
        target = rels[sheet.attrib[rid]]
        path = target.lstrip('/') if target.startswith('/') else posixpath.normpath('xl/' + target)
        result = []
        with archive.open(path) as stream:
            for _, element in ET.iterparse(stream, events=('end',)):
                if element.tag.endswith('}mergeCell'):
                    c1, r1, c2, r2 = range_boundaries(element.attrib['ref'])
                    if r1 <= MAX_HEADER_ROW:
                        result.append((r1 - 1, c1 - 1, r2 - 1, c2 - 1))
                element.clear()
        return result


def detect_bounds(raw, merges, fallback):
    limit = min(len(raw), MAX_HEADER_ROW)
    candidates = []
    for r in range(limit):
        values = [clean(v) for v in raw.iloc[r].tolist() if clean(v)]
        hits = sum(label(v) for v in values)
        identity = any(re.search(r"insured|plano|^pla$|lossref|claimno|dateofloss|^dol$|^dateof$", norm(v)) for v in values)
        if hits >= 3 and identity and not _data_row(values):
            candidates.append((r, hits))
    start = candidates[0][0] if candidates else int(fallback(raw.head(MAX_HEADER_ROW)))
    # Pull a close merged parent into the band, but never a full-sheet title.
    width = raw.shape[1]
    for r1, c1, r2, c2 in sorted(merges, reverse=True):
        if start - 4 <= r1 < start and r2 <= start and 1 < c2-c1+1 < max(4, width*.8):
            if r1 < len(raw) and c1 < width and label(raw.iat[r1, c1]):
                start = min(start, r1)
    end = start
    for r in range(start + 1, min(len(raw), start + 8)):
        values = [clean(v) for v in raw.iloc[r].tolist() if clean(v)]
        if _data_row(values):
            break
        if values and sum(label(v) for v in values) >= max(1, len(values)*.5):
            end = r
            continue
        if not values:
            lookahead = any(sum(label(v) for v in raw.iloc[n].tolist()) >= 2 and not _data_row(raw.iloc[n].tolist()) for n in range(r+1, min(len(raw), r+3)))
            vertical = any(r1 <= r <= r2 and r2 < start+8 for r1, _, r2, _ in merges)
            if lookahead or vertical:
                end = r
                continue
        break
    return start + 1, end + 1, not bool(candidates)


def parse_frame(raw, merges, fallback, start_row=None, end_row=None, data_ranges=None):
    if raw.empty:
        return {'columns': [], 'rows': [], 'total_rows': 0, 'header_preview': {'available': True, 'rows': [], 'columns': [], 'merges': [], 'header_start_row': 1, 'header_end_row': 1, 'needs_review': True}}
    explicit = start_row is not None or end_row is not None
    if explicit:
        if start_row is None or end_row is None or not 1 <= start_row <= end_row <= min(MAX_HEADER_ROW, len(raw)):
            raise ValueError(f"Rentang header harus lengkap, antara baris 1–{min(MAX_HEADER_ROW, len(raw))}.")
        start, end, uncertain = start_row, end_row, False
    else:
        start, end, uncertain = detect_bounds(raw, merges, fallback)
    width = raw.shape[1]
    inferred_groups = []
    # Some workbooks use centered text without a real horizontal merge.
    # Extend only an explicit proportional-treaty group over adjacent QS/SPL leaves,
    # never over arbitrary empty cells or the following BPPDAN/Fac column.
    for r in range(start-1, end):
        for c in range(width):
            if norm(raw.iat[r, c]) != 'proportionaltreaty':
                continue
            children = []
            for child in range(c, width):
                if child != c and any(clean(raw.iat[level, child]) for level in range(start-1, r+1) if not any(r1 <= level <= r2 and c1 <= child <= c2 for r1,c1,r2,c2 in merges)):
                    break
                leaves = [norm(raw.iat[level, child]) for level in range(r+1, end) if clean(raw.iat[level, child])]
                if not leaves or leaves[-1] not in {'qs','qts','spl','surplus','quotashare','1stsurplus','2ndsurplus'}:
                    break
                children.append(child)
            if len(children) > 1 and not any(r1 <= r <= r2 and c1 <= c and c2 >= children[-1] for r1,c1,r2,c2 in merges):
                inferred_groups.append((r, c, children[-1], clean(raw.iat[r,c])))
    paths = []
    for c in range(width):
        parts = []
        for r in range(start-1, end):
            value = clean(raw.iat[r, c])
            if not value:
                for r1, c1, r2, c2 in merges:
                    if r1 <= r <= r2 and c1 <= c <= c2 and r1 >= start-1:
                        value = clean(raw.iat[r1, c1])
                        break
            if not value:
                for group_row, first_col, last_col, title in inferred_groups:
                    if r == group_row and first_col <= c <= last_col:
                        value = title
                        break
            if value and (not parts or norm(parts[-1]) != norm(value)):
                parts.append(value)
        paths.append(' / '.join(parts))
    from openpyxl.utils import get_column_letter
    used = set()
    headers = []
    for c, path in enumerate(paths):
        base = path or f"[Tanpa header — {get_column_letter(c+1)}]"
        name = base if base not in used else f"{base} [kolom {get_column_letter(c+1)}]"
        used.add(name)
        headers.append(name)
    from .claim_data_ranges import select_data_rows
    selected_ranges, excluded = select_data_rows(raw, headers, end, data_ranges)
    def included(number):
        return any(first <= number <= last for first, last in selected_ranges)
    rows = []
    for r in range(end, len(raw)):
        if not included(r+1):
            continue
        values = raw.iloc[r].tolist()
        if not any(clean(v) for v in values):
            continue
        rows.append({'excel_row': r+1, 'data': {h: clean(v) for h, v in zip(headers, values)},
                     'cell_types': {h: 'blank' if not clean(v) else 'boolean' if isinstance(v, bool) else 'number' if isinstance(v, Number) else 'date' if isinstance(v, (date, datetime, pd.Timestamp)) else 'text' for h, v in zip(headers, values)}})
    # Unnamed populated columns or questionable first data require human confirmation.
    if not explicit:
        uncertain |= bool(inferred_groups)
        uncertain |= any(not paths[c] and any(clean(raw.iat[r, c]) for r in range(end, min(end+5, len(raw)))) for c in range(width))
        if rows:
            first = list(rows[0]['data'].values())
            uncertain |= sum(label(v) for v in first if v) >= 2
    preview_width = min(width, 100)
    first_row = 1
    last_row = min(len(raw), max(40, end+5, start+8))
    preview_numbers = sorted(set(range(first_row, last_row+1)) | set(range(max(end+1, len(raw)-12), len(raw)+1)) | {n for first,last in selected_ranges for n in (first,last)})
    return {'columns': headers, 'rows': rows, 'total_rows': len(rows),
            'header_start_row': start, 'header_end_row': end, 'data_ranges': selected_ranges,
            'header_preview': {'available': True, 'selection_applied': data_ranges is not None, 'header_start_row': start, 'header_end_row': end, 'needs_review': bool(uncertain), 'data_ranges': selected_ranges, 'excluded_rows': excluded, 'sheet_last_row': len(raw),
                'columns': [get_column_letter(c+1) for c in range(preview_width)],
                'headers': headers[:preview_width], 'total_columns': width,
                'rows': [{'row_number': r+1, 'values': [clean(v) for v in raw.iloc[r].tolist()[:preview_width]]} for r in (number-1 for number in preview_numbers)],
                'merges': [{'start_row': r1+1, 'end_row': r2+1, 'start_column': c1+1, 'end_column': c2+1} for r1,c1,r2,c2 in merges if r1+1 >= first_row and r1+1 <= last_row and c1 < preview_width],
                'sample_values': rows[0]['data'] if rows else {}, 'preview_first_row': first_row,
                'inferred_groups': [{'row': r+1, 'start_column': c1+1, 'end_column': c2+1, 'label': title} for r,c1,c2,title in inferred_groups],
                'preview_last_row': last_row, 'max_header_row': min(len(raw), MAX_HEADER_ROW)}}

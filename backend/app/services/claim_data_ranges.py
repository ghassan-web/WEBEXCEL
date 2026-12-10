"""Physical worksheet row selection shared by InfoPack and OS Cedant preview."""
import re


def select_data_rows(raw, headers, header_end, explicit=None):
    last = len(raw)
    if explicit is not None:
        if not explicit:
            raise ValueError('Pilih minimal satu rentang baris isi.')
        ranges = []
        for pair in explicit:
            if len(pair) != 2 or any(isinstance(v, bool) or not isinstance(v, int) for v in pair):
                raise ValueError('Nomor baris isi harus bilangan bulat.')
            a,b = pair
            if not header_end < a <= b <= last:
                raise ValueError(f'Rentang isi harus setelah header dan tidak melewati baris {last}.')
            ranges.append((a,b))
        ranges.sort()
        if any(b >= c for (_,b),(c,_) in zip(ranges,ranges[1:])):
            raise ValueError('Rentang baris isi tidak boleh tumpang tindih.')
        return ranges, []
    def text(value):
        s=str(value).strip()
        return '' if s.lower() in {'nan','none','nat','<na>'} else s
    identity = [i for i,h in enumerate(headers) if re.search(r'loss\s*ref|claim\s*(no|number)|\bpla\b|doc\s*no',h,re.I)]
    label = re.compile(r'^(?:(?:grand|sub|overall)\s*total|total(?:\s+(?:amount|claim|loss|outstanding|idr|usd))?|notes?|remarks?|catatan|keterangan)\b',re.I)
    selected=[]; excluded=[]
    for i in range(header_end,last):
        values=[text(v) for v in raw.iloc[i].tolist()]
        filled=[v for v in values if v]
        if not filled:
            continue
        matched=[v for v in filled if label.match(v)]
        valid_ref=any(values[c] and not label.match(values[c]) for c in identity)
        # Sparse summary/note with no claim identity: exclude; retain uncertain detail.
        if matched and not valid_ref and len(filled) <= max(4,len(headers)//2):
            excluded.append({'row_number':i+1,'reason':'total atau catatan'})
            continue
        selected.append(i+1)
    ranges=[]
    for number in selected:
        if ranges and ranges[-1][1]+1 == number:
            ranges[-1]=(ranges[-1][0],number)
        else:
            ranges.append((number,number))
    return ranges,excluded

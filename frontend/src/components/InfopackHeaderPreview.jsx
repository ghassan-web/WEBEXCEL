import { useEffect, useState } from "react";
import { getInfopackHeaderPreview, reparseInfopackHeader } from "../services/api";

export default function InfopackHeaderPreview({ preview, tableId, sheetName, disabled = false, onApply, onDirtyChange }) {
  const [data, setData] = useState(preview || null);
  const [start, setStart] = useState(1);
  const [end, setEnd] = useState(1);
  const [ranges, setRanges] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [source, setSource] = useState(null);
  const [password, setPassword] = useState("");
  const [dirty, setDirty] = useState(false);
  const [previewPage, setPreviewPage] = useState(0);
  const pageSize = 250;
  const locked = busy || disabled;
  const acceptPreview = (next) => {
    setPreviewPage(0); setData(next); setStart(next?.header_start_row || 1); setEnd(next?.header_end_row || 1); setRanges(next?.data_ranges || []); setDirty(false);
  };
  useEffect(() => {
    let active = true;
    setError(""); setSource(null); setPassword(""); setDirty(false);
    if (preview) { acceptPreview(preview); return () => { active = false; }; }
    if (!tableId) { setData(null); return () => { active = false; }; }
    setBusy(true);
    getInfopackHeaderPreview(tableId).then((result) => { if (active) acceptPreview(result); })
      .catch((err) => { if (active) setError(err.message); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [preview, tableId, sheetName]);
  useEffect(() => { onDirtyChange?.(dirty || busy); }, [dirty, busy, onDirtyChange]);
  const loadSource = async () => {
    if (!source || !tableId) return;
    setBusy(true); setError("");
    try {
      const fd = new FormData(); fd.append("file", source); fd.append("preview_only", "true");
      if (password) fd.append("excel_password", password);
      const result = await reparseInfopackHeader(tableId, fd);
      acceptPreview(result.header_preview); setDirty(true);
    } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  const apply = async () => {
    setBusy(true); setError("");
    try { const result = await onApply(start, end, source, password, ranges); if (result?.header_preview) acceptPreview(result.header_preview); setDirty(false); }
    catch (err) { setError(err.message); }
    finally { setBusy(false); }
  };
  const maxHeader = Math.min(data?.preview_last_row || 200, data?.max_header_row || 200);
  const valid = Number.isInteger(start) && Number.isInteger(end) && start >= (data?.preview_first_row || 1) && end >= start && end <= maxHeader && ranges.length > 0 && ranges.every(([a,b],i) => Number.isInteger(a) && Number.isInteger(b) && a > end && b >= a && b <= data.sheet_last_row && ranges.every(([c,d],j) => i === j || b < c || a > d));
  const columns = data?.columns || [];
  const allRows = data?.rows || [];
  const pageCount = Math.max(1, Math.ceil(allRows.length / pageSize));
  const currentPage = Math.min(previewPage, pageCount - 1);
  const visibleRows = allRows.slice(currentPage * pageSize, (currentPage + 1) * pageSize);
  const visibleFirst = visibleRows[0]?.row_number || 1;
  const visibleLast = visibleRows[visibleRows.length - 1]?.row_number || 1;
  return (
    <details open className="rounded-[var(--radius-control)] border border-[var(--color-line)] bg-[var(--color-surface)]">
      <summary className="cursor-pointer px-4 py-3 text-xs font-semibold bg-[var(--color-surface-sunken)]">Preview header & data · {sheetName}</summary>
      <div className="p-4 space-y-3">
        {busy && <p className="text-xs text-[var(--color-ink-muted)]">Membaca preview sheet…</p>}
        {error && <p role="alert" className="text-xs text-[var(--color-danger)]">{error}</p>}
        {data?.requires_source_file && <p className="text-xs text-[var(--color-ink-muted)]">{data.message}</p>}
        {(data?.requires_source_file || source) && (
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-xs">File Excel asli<input type="file" accept=".xlsx,.xls,.xlsm,.xlsb" disabled={locked} onChange={(e) => { setSource(e.target.files?.[0] || null); setDirty(true); }} className="block text-xs mt-1" /></label>
            <label className="text-xs">Password jika diperlukan<input type="password" value={password} disabled={locked} onChange={(e) => setPassword(e.target.value)} autoComplete="off" className="block mt-1 rounded border border-[var(--color-line)] bg-[var(--color-surface)] px-2 py-1.5" /></label>
            <button type="button" disabled={!source || locked} onClick={loadSource} className="px-3 py-2 rounded border border-[var(--color-line)] text-xs disabled:opacity-50">Tampilkan preview sumber</button>
          </div>
        )}
        {data?.available && <>
          <div className="flex flex-wrap items-end gap-3 text-xs">
            <label>Baris awal header<input type="number" min={data.preview_first_row || 1} max={maxHeader} value={start} disabled={locked} onChange={(e) => { setStart(Number(e.target.value)); setDirty(true); }} className="block w-20 mt-1 px-2 py-1.5 rounded border border-[var(--color-line)] bg-[var(--color-surface)]" /></label>
            <label>Baris akhir header<input type="number" min={start} max={maxHeader} value={end} disabled={locked} onChange={(e) => { setEnd(Number(e.target.value)); setDirty(true); }} className="block w-20 mt-1 px-2 py-1.5 rounded border border-[var(--color-line)] bg-[var(--color-surface)]" /></label>
            <span className="text-[var(--color-ink-muted)]">Biru: header · hijau: isi terpilih · abu-abu: dilewati</span>
          </div>
          <div className="space-y-2 text-xs">
            <p className="font-semibold">Baris isi yang akan diproses</p>
            {ranges.map(([a,b],i) => <div key={i} className="flex flex-wrap items-end gap-3">
              <span>{i ? `Lanjutan ${i}` : "Rentang utama"}</span>
              {[0,1].map(j => <label key={j}>{j ? "Baris akhir isi" : "Baris awal isi"}<input type="number" min={end+1} max={data.sheet_last_row} value={j ? b : a} disabled={locked} onChange={e => { setRanges(ranges.map((r,n) => n === i ? r.map((v,k) => k === j ? Number(e.target.value) : v) : r)); setDirty(true); }} className="block w-24 mt-1 px-2 py-1.5 rounded border border-[var(--color-line)] bg-[var(--color-surface)]" /></label>)}
              {i > 0 && <button type="button" disabled={locked} aria-label={`Hapus rentang ${i+1}`} onClick={() => {setRanges(ranges.filter((_,n) => n !== i)); setDirty(true);}} className="px-2 py-1.5 border rounded">×</button>}
            </div>)}
            <button type="button" disabled={locked} onClick={() => {const a = ranges.length ? ranges[ranges.length-1][1]+1 : end+1; setRanges([...ranges,[a,a]]); setDirty(true);}} className="px-3 py-2 rounded border border-[var(--color-line)]">＋ Tambah rentang isi</button>
            {!valid && <p role="alert" className="text-[var(--color-danger)]">Isi harus setelah header, rentang tidak tumpang tindih, dan tidak melewati baris {data.sheet_last_row}.</p>}
            <p className="text-[var(--color-ink-muted)]">Saran awal melewati total dan catatan yang dikenali. Periksa rentang sebelum menerapkan. Semua baris tersedia di preview, termasuk baris yang dilewati; nomor baris mengikuti Excel asli.</p>
          </div>
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <span>Baris {allRows.length ? visibleFirst : 0}–{allRows.length ? visibleLast : 0} dari {data.sheet_last_row || 0} · 250 baris per halaman</span>
            <button type="button" disabled={currentPage === 0} onClick={() => setPreviewPage(currentPage - 1)} className="px-2 py-1.5 rounded border disabled:opacity-40">Sebelumnya</button>
            <span>Halaman {currentPage + 1} / {pageCount}</span>
            <button type="button" disabled={currentPage >= pageCount - 1} onClick={() => setPreviewPage(currentPage + 1)} className="px-2 py-1.5 rounded border disabled:opacity-40">Berikutnya</button>
            <label>Ke baris <input type="number" min="1" max={data.sheet_last_row || 1} key={currentPage} defaultValue={visibleFirst} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} onBlur={(e) => { const n = Number(e.target.value); if (Number.isInteger(n) && n >= 1 && n <= data.sheet_last_row) setPreviewPage(Math.floor((n - 1) / pageSize)); }} className="w-24 px-2 py-1.5 rounded border border-[var(--color-line)] bg-[var(--color-surface)]" /></label>
          </div>
          <div key={`${tableId}-${currentPage}`} className="max-h-80 overflow-auto rounded border border-[var(--color-line)]">
            <table className="text-xs border-collapse w-full"><thead><tr><th className="sticky left-0 bg-[var(--color-surface-sunken)] px-2 py-2 border border-[var(--color-line)]">Baris</th>{columns.map((col) => <th key={col} className="min-w-32 px-2 py-2 border border-[var(--color-line)] bg-[var(--color-surface-sunken)]">{col}</th>)}</tr></thead>
              <tbody>{visibleRows.map((row) => <tr key={row.row_number}>
                <th className="sticky left-0 px-2 py-2 bg-[var(--color-surface-sunken)] border border-[var(--color-line)] font-normal">{row.row_number}</th>
                {columns.map((col, c) => {
                  const merge = (data.merges || []).find((m) => row.row_number >= m.start_row && row.row_number <= m.end_row && c+1 >= m.start_column && c+1 <= m.end_column);
                  if (merge && (row.row_number !== Math.max(merge.start_row, visibleFirst) || c+1 !== merge.start_column)) return null;
                  return <td key={col} rowSpan={merge ? Math.min(merge.end_row, visibleLast)-Math.max(merge.start_row, visibleFirst)+1 : 1} colSpan={merge ? Math.min(merge.end_column, columns.length)-merge.start_column+1 : 1} className={`px-2 py-2 border border-[var(--color-line)] max-w-64 break-words ${row.row_number >= start && row.row_number <= end ? "bg-[var(--color-brand-soft)]" : ranges.some(([a,b]) => row.row_number >= a && row.row_number <= b) ? "bg-[var(--color-valid-soft)]" : "bg-[var(--color-surface-sunken)] text-[var(--color-ink-muted)]"}`}>{(merge ? allRows[merge.start_row - 1]?.values[merge.start_column - 1] : row.values[c]) || " "}</td>;
                })}
              </tr>)}</tbody>
            </table>
          </div>
          {data.total_columns > columns.length && <p className="text-xs text-[var(--color-ink-muted)]">Preview menampilkan {columns.length} dari {data.total_columns} kolom. Semua kolom tetap dibaca saat proses.</p>}
          {data.needs_review && <p className="text-xs text-[var(--color-warning)]">Periksa batas header bila diperlukan. Jika tidak diubah, hasil scan otomatis akan digunakan.</p>}
          <div className="flex justify-between items-center gap-3 flex-wrap">
            <span className="text-xs text-[var(--color-ink-muted)]">{dirty ? "Perubahan belum diterapkan; mapping belum diperbarui." : "Periksa hasil nama kolom dan contoh nilainya pada tabel mapping di bawah."}</span>
            <button type="button" disabled={locked || !valid} onClick={apply} className="px-3 py-2 text-xs rounded bg-[var(--color-brand)] text-white disabled:opacity-50">Terapkan & baca ulang sheet ini</button>
          </div>
        </>}
      </div>
    </details>
  );
}

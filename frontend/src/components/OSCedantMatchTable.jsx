const amounts = new Set(["outstanding_cedant", "outstanding_internal", "outstanding_cedant_idr", "outstanding_internal_idr", "selisih", "selisih_idr", "os_rate", "surplus_infopack", "qs_infopack", "outstanding_infopack", "outstanding_infopack_idr", "treaty_share_percent"]);
const basisHeaders = {
  outstanding_internal_net: "Net Internal",
  outstanding_internal_ourloss: "Our Loss Internal",
  outstanding_internal_idr_net: "Net Internal IDR",
  outstanding_internal_idr_ourloss: "Our Loss Internal IDR",
  selisih_net: "Selisih Net",
  selisih_ourloss: "Selisih Our Loss",
  selisih_idr_net: "Selisih Net IDR",
  selisih_idr_ourloss: "Selisih Our Loss IDR",
};
const isAmount = (column) => amounts.has(column) || Object.hasOwn(basisHeaders, column);
function display(value, column) {
  if (value === null || value === undefined || value === "") return "—";
  if (isAmount(column)) return Number(value).toLocaleString("id-ID", {minimumFractionDigits: column === "os_rate" ? 0 : 2, maximumFractionDigits: column === "os_rate" ? 6 : 2});
  if (column === "match_at") return String(value).replace("T", " ").replace(/\.\d+(?:\+00:00|Z)$/, " UTC");
  return String(value);
}

export default function OSCedantMatchTable({ rows, columns, summary, previewRows = [] }) {
  const totals = {
    outstanding_infopack: summary.total_cedant_outstanding,
    outstanding_infopack_idr: summary.total_cedant_outstanding_idr,
    outstanding_cedant: summary.total_cedant_outstanding,
    outstanding_internal: summary.total_master_outstanding,
    outstanding_cedant_idr: summary.total_cedant_outstanding_idr,
    outstanding_internal_idr: summary.total_master_outstanding_idr,
    selisih: summary.total_variance,
    selisih_idr: summary.total_variance_idr,
    flag_hitung: summary.total_base_keys,
    ...summary.basis_totals,
  };
  const notes = previewRows.filter(row => row.base_row?.catatan);
  return <>
    <div className="px-4 py-3 text-xs text-[var(--color-ink-muted)] border-b border-[var(--color-line)]">
      Nominal asli tetap ditampilkan. Flag hitung 1 pada kemunculan pertama baris sumber POV, lalu 0. Selisih memperhitungkan flag sebelum dijumlahkan.
    </div>
    <div className="max-h-[65vh] overflow-auto table-scroll" tabIndex={0} role="region" aria-label="Tabel hasil perbandingan">
      <table className="min-w-full text-xs border-separate border-spacing-0 [&_thead_th]:sticky [&_thead_th]:top-0 [&_thead_th]:z-10 [&_thead_th]:border-b [&_thead_th]:border-[var(--color-line)]">
        <thead><tr className="border-b border-[var(--color-line)]">
          {columns.map(column => <th key={column} className={`px-3 py-3 whitespace-nowrap font-semibold ${isAmount(column) || column === "flag_hitung" ? "text-right" : "text-left"} ${(column.endsWith("_cedant") || column.endsWith("_infopack")) ? "bg-[var(--color-brand-soft)]" : column.endsWith("_internal") ? "bg-[var(--color-valid-soft)]" : "bg-[var(--color-surface-sunken)]"}`}>{basisHeaders[column] || column}</th>)}
        </tr></thead>
        <tbody className="divide-y divide-[var(--color-line)]/60">
          {!rows.length && <tr><td colSpan={columns.length} className="py-8 text-center text-[var(--color-ink-muted)]">Tidak ada baris yang cocok dengan filter.</td></tr>}
          {rows.map(row => <tr key={row.base_row.match_id} className="hover:bg-[var(--color-surface-sunken)]/50">
            {columns.map(column => <td key={column} className={`px-3 py-2 align-top ${isAmount(column) || column === "flag_hitung" ? "text-right font-mono whitespace-nowrap" : "text-left"} ${column === "flag_hitung" ? "bg-[var(--color-brand-soft)] font-semibold" : ""}`}>
              {column === "flag_match" ? <span className={`inline-flex px-2 py-1 rounded text-[11px] font-semibold whitespace-nowrap ${row.base_row.flag_match === "MATCHING" ? "bg-[var(--color-valid-soft)] text-[var(--color-valid)]" : "bg-[var(--color-danger-soft)] text-[var(--color-danger)]"}`}>{row.base_row.flag_match}</span> : <span className={column.startsWith("insured_") || column.startsWith("keterangan_") ? "block min-w-48 max-w-80 break-words" : "whitespace-nowrap"}>{display(row.base_row[column], column)}</span>}
            </td>)}
          </tr>)}
        </tbody>
        <tfoot><tr className="border-t-2 border-[var(--color-line)] bg-[var(--color-surface-sunken)] font-semibold">
          {columns.map((column,index) => <td key={column} className={`px-3 py-3 whitespace-nowrap ${isAmount(column) || column === "flag_hitung" ? "text-right font-mono" : "text-left"}`}>{index === 0 ? "Total seluruh hasil" : Object.hasOwn(totals,column) ? display(totals[column],column) : ""}</td>)}
        </tr></tfoot>
      </table>
    </div>
    <p className="px-4 py-3 text-xs text-[var(--color-ink-muted)]">Total dihitung sekali per baris sumber, bukan SUM nominal yang berulang. Total nominal asli tidak digabung jika currency berbeda. Total seluruh hasil tetap sama saat filter atau halaman preview diganti.</p>
    {notes.length > 0 && <details className="px-4 pb-3 text-xs"><summary className="cursor-pointer text-[var(--color-warning)]">Catatan perhitungan pada preview ({notes.length})</summary><ul className="mt-2 space-y-1">{notes.slice(0,30).map(row => <li key={row.base_row.match_id}>Match {row.base_row.match_id}: {row.base_row.catatan}</li>)}</ul>{notes.length > 30 && <p className="mt-2">Menampilkan 30 catatan pertama.</p>}</details>}
  </>;
}

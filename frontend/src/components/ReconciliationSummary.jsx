import {summaryModel} from '../utils/reconciliationSummary';

function compactAmount(value) {
  if(value==null || !Number.isFinite(Number(value))) return {amount:'—',unit:''};
  const n=Number(value),absolute=Math.abs(n);
  const [scale,unit]=absolute>=1e12?[1e12,'triliun']:absolute>=1e9?[1e9,'miliar']:absolute>=1e6?[1e6,'juta']:[1,''];
  const text=(absolute/scale).toLocaleString('id-ID',{minimumFractionDigits:2,maximumFractionDigits:2});
  return {amount:n<0?`(${text})`:text,unit};
}

export default function ReconciliationSummary({summary,formatAmount}) {
  const model=summaryModel(summary);
  const labels={net:'NET',ourloss:'OURLOSS'};
  const periods=summary.scope_periods || [];
  const periodText=periods.length===1?`${String(periods[0].month).padStart(2,'0')}/${periods[0].year}`:periods.length?`${periods.length} periode`:'Periode sesuai perbandingan';
  const number=value=>Number(value||0).toLocaleString('id-ID');
  const rupiah=value=>value==null?'—':Number(value)<0?`(Rp${formatAmount(Math.abs(Number(value)))})`:`Rp${formatAmount(value)}`;
  const matchedByBasis=Object.fromEntries(model.matchedCards.map(card=>[card.id.replace('matched-',''),card]));
  const badge='rounded-md px-2 py-0.5 text-[10px] font-medium';
  return <section className="space-y-4" aria-label="Ringkasan rekonsiliasi sesuai POV dan basis">
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0 space-y-1.5">
        <h2 className="text-lg sm:text-xl font-semibold tracking-tight text-[var(--color-ink)]">Hasil rekonsiliasi</h2>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-[var(--color-ink-muted)]">
          <span className="font-medium text-[var(--color-ink)] break-all">{summary.cedant_name || summary.result_table || 'Tabel pembanding terpilih'}</span>
          {summary.cedant_code&&<span className="rounded border border-[var(--color-line)] bg-[var(--color-surface)] px-1.5 py-0.5 text-[10px] text-[var(--color-brand)]">{summary.cedant_code}</span>}
          <span>{periodText}</span><span aria-hidden="true">·</span><span>{summary.pov_label}</span>
        </div>
      </div>
      <span className={`${badge} border border-[var(--color-line)] bg-[var(--color-surface)] text-[var(--color-ink-muted)]`}>Basis: {model.bases.map(key=>labels[key]).join(' + ')}</span>
    </div>

    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-[var(--color-line)] pb-3 text-[11px] text-[var(--color-ink-muted)]">
      <span className="inline-flex items-center gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-[var(--color-valid)]" aria-hidden="true"/><strong className="text-base font-semibold tabular-nums text-[var(--color-ink)]">{number(summary.total_matched)}</strong> pasangan matched</span>
      <span className="inline-flex items-center gap-1.5"><span className="h-1.5 w-1.5 rounded-full bg-[var(--color-warning)]" aria-hidden="true"/><strong className="text-base font-semibold tabular-nums text-[var(--color-ink)]">{number(summary.not_matched)}</strong> tanpa pasangan</span>
      <span><strong className="mr-1 text-base font-semibold tabular-nums text-[var(--color-ink)]">{Number(summary.match_rate_pct||0).toLocaleString('id-ID')}%</strong> match rate</span>
      <span>{number(summary.total_base_keys)} baris sumber POV</span>
    </div>

    <div>
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2"><h3 className="text-xs font-semibold text-[var(--color-ink)]">Outstanding dalam cakupan POV</h3><span className="text-[10px] text-[var(--color-ink-muted)]">Seluruh nilai dalam IDR</span></div>
      <div className={`grid grid-cols-1 gap-3 ${model.amountCards.length===3?'md:grid-cols-3':'sm:grid-cols-2'}`}>
        {model.amountCards.map(card=>{
          const counterpart=card.id==='counterpart';
          const matched=counterpart?model.internalPOV:!model.internalPOV;
          const short=compactAmount(card.value);
          const title=counterpart?model.counterpart:`${labels[card.id.replace('internal-','')]} Internal`;
          return <div key={card.id} className="min-w-0 rounded-xl border border-[var(--color-line)] bg-[var(--color-surface)] p-4 sm:p-5" aria-label={card.label}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2"><span className="text-[10px] font-semibold uppercase tracking-wider text-[var(--color-ink-muted)]">{title}</span><span className={`${badge} ${counterpart?'bg-[var(--color-valid-soft)] text-[var(--color-valid)]':'bg-[var(--color-brand-soft)] text-[var(--color-brand)]'}`}>{matched?'Matched saja':'Seluruh cakupan'}</span></div>
            <div className="flex flex-wrap items-baseline gap-x-1.5"><span className="text-2xl font-semibold tracking-tight tabular-nums text-[var(--color-ink)]">{short.amount}</span>{short.unit&&<span className="text-xs text-[var(--color-ink-muted)]">{short.unit}</span>}</div>
            <p className="mt-1.5 text-[11px] tabular-nums text-[var(--color-ink-muted)] break-all">{rupiah(card.value)}</p>
          </div>;
        })}
      </div>
    </div>

    <div className="overflow-hidden rounded-xl border border-[var(--color-line)] bg-[var(--color-surface)]">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--color-line)] px-4 py-3 sm:px-5"><h3 className="text-xs font-semibold text-[var(--color-ink)]">Selisih perbandingan</h3><span className="text-[10px] text-[var(--color-ink-muted)]">{model.direction} · IDR</span></div>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[420px] table-fixed text-left text-xs">
          <thead className="bg-[var(--color-surface-sunken)] text-[10px] text-[var(--color-ink-muted)]"><tr><th className="w-[16%] px-3 py-2.5 font-medium sm:px-5">Basis</th><th className="px-3 py-2.5 font-medium sm:px-5">Seluruh hasil POV<span className="block mt-0.5 font-normal">Termasuk tanpa pasangan</span></th><th className="px-3 py-2.5 font-medium sm:px-5">Khusus matched<span className="block mt-0.5 font-normal">Hanya klaim berpasangan</span></th></tr></thead>
          <tbody>{model.bases.map(key=>{
            const all=model.varianceCards.find(card=>card.id===`variance-${key}`);
            const matched=matchedByBasis[key];
            return <tr key={key} className="border-b border-[var(--color-line)]"><td className="px-3 py-3.5 text-[11px] font-semibold text-[var(--color-brand)] sm:px-5">{labels[key]}</td><td className="px-3 py-3.5 text-sm font-semibold tabular-nums text-[var(--color-ink)] sm:px-5">{formatAmount(all?.value)}</td><td className={`px-3 py-3.5 text-sm font-semibold tabular-nums sm:px-5 ${matched?.value===0?'text-[var(--color-valid)]':'text-[var(--color-warning)]'}`}>{formatAmount(matched?.value)}</td></tr>;
          })}</tbody>
        </table>
      </div>
      {model.matchedCards.length>0?<details className="px-4 py-3 text-[11px] sm:px-5">
        <summary className="cursor-pointer text-[var(--color-brand)]">Rincian nominal matched dan status pasangan</summary>
        <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">{model.matchedCards.map(card=><div key={card.id} className="space-y-1.5 text-[var(--color-ink-muted)]"><p className="font-semibold text-[var(--color-brand)]">{labels[card.id.replace('matched-','')]}</p><div>Internal matched<strong className="block font-medium tabular-nums text-[var(--color-ink)]">{rupiah(card.internal)}</strong></div><div>{model.counterpart} matched<strong className="block font-medium tabular-nums text-[var(--color-ink)]">{rupiah(card.counterpart)}</strong></div><p className="text-[10px]">Exact {number(card.exact)} · berbeda nominal {number(card.different)} · belum dapat dinilai {number(card.unvalued)}</p></div>)}</div>
        <p className="mt-3 text-[10px] text-[var(--color-ink-muted)]">Tiap baris sumber dihitung sekali meskipun memiliki beberapa pasangan.</p>
      </details>:<p className="px-4 py-3 text-[11px] text-[var(--color-ink-muted)] sm:px-5">Subtotal matched belum tersedia pada hasil ini.</p>}
    </div>
    <p className="text-[10px] text-[var(--color-ink-muted)]">Ringkasan memakai seluruh hasil dalam cakupan, bukan hanya preview. Tanda — berarti belum dapat dihitung. NET dan OURLOSS tidak dijumlahkan.</p>
  </section>;
}

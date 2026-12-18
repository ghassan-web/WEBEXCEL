import { summaryModel } from "../utils/reconciliationSummary";
import {
  CheckCircleIcon,
  ExclamationTriangleIcon,
  ScaleIcon,
  ChevronDownIcon,
  ChartBarIcon,
} from "@heroicons/react/24/outline";

function compactAmount(value) {
  if (value == null || !Number.isFinite(Number(value))) {
    return { amount: "-", unit: "" };
  }
  const n = Number(value);
  const absolute = Math.abs(n);
  const [scale, unit] =
    absolute >= 1e12
      ? [1e12, "triliun"]
      : absolute >= 1e9
        ? [1e9, "miliar"]
        : absolute >= 1e6
          ? [1e6, "juta"]
          : [1, ""];
  const text = (absolute / scale).toLocaleString("id-ID", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return { amount: n < 0 ? `(${text})` : text, unit };
}

export default function ReconciliationSummary({ summary, formatAmount }) {
  const model = summaryModel(summary);
  const labels = { net: "NET", ourloss: "OURLOSS" };
  const periods = summary.scope_periods || [];
  const periodText =
    periods.length === 1
      ? `${String(periods[0].month).padStart(2, "0")}/${periods[0].year}`
      : periods.length
        ? `${periods.length} periode`
        : "Periode sesuai perbandingan";

  const number = (value) => Number(value || 0).toLocaleString("id-ID");
  const rupiah = (value) =>
    value == null
      ? "-"
      : Number(value) < 0
        ? `(Rp${formatAmount(Math.abs(Number(value)))})`
        : `Rp${formatAmount(value)}`;

  const matchedByBasis = Object.fromEntries(
    model.matchedCards.map((card) => [card.id.replace("matched-", ""), card])
  );
  const matchRate = Math.min(100, Math.max(0, Number(summary.match_rate_pct || 0)));

  return (
    <section
      className="space-y-4"
      aria-label="Ringkasan rekonsiliasi sesuai POV dan basis"
    >
      {/* Top Executive Summary Card: Context + KPI Strip + Match Rate Bar */}
      <div className="rounded-xl border border-[var(--color-line)] bg-[var(--color-surface)] p-4 sm:p-5 shadow-[var(--shadow-card)] space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base sm:text-lg font-bold tracking-tight text-[var(--color-ink)]">
                Hasil Rekonsiliasi
              </h2>
              {summary.cedant_code && (
                <span className="rounded-md border border-[var(--color-brand-line)] bg-[var(--color-brand-soft)] px-2 py-0.5 text-[11px] font-mono font-semibold text-[var(--color-brand)]">
                  {summary.cedant_code}
                </span>
              )}
              <span className="rounded-md border border-[var(--color-line)] bg-[var(--color-surface-sunken)] px-2 py-0.5 text-[11px] font-medium text-[var(--color-ink-body)]">
                Basis: {model.bases.map((key) => labels[key]).join(" + ")}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-[var(--color-ink-muted)]">
              <span className="font-semibold text-[var(--color-ink-body)] break-all">
                {summary.cedant_name || summary.result_table || "Tabel pembanding terpilih"}
              </span>
              <span aria-hidden="true">|</span>
              <span>{periodText}</span>
              <span aria-hidden="true">|</span>
              <span className="font-medium text-[var(--color-brand)]">
                {summary.pov_label}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-2 text-right">
            <div className="px-3 py-1.5 rounded-lg bg-[var(--color-surface-sunken)] border border-[var(--color-line)]">
              <span className="block text-[10px] uppercase tracking-wider font-semibold text-[var(--color-ink-muted)]">
                Match Rate
              </span>
              <span className="text-base font-bold tabular-nums text-[var(--color-ink)]">
                {matchRate.toLocaleString("id-ID")}%
              </span>
            </div>
          </div>
        </div>

        {/* Visual Match Rate Progress Bar */}
        <div className="space-y-1.5">
          <div className="h-2 w-full rounded-full bg-[var(--color-surface-sunken)] overflow-hidden border border-[var(--color-line)]/60">
            <div
              className="h-full rounded-full transition-all duration-300"
              style={{
                width: `${matchRate}%`,
                backgroundColor:
                  matchRate >= 80
                    ? "var(--color-valid)"
                    : matchRate >= 50
                      ? "var(--color-warning)"
                      : "var(--color-danger)",
              }}
            />
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1">
            <div className="flex items-center gap-2 rounded-lg bg-[var(--color-valid-soft)]/70 border border-[var(--color-valid)]/20 px-3 py-2">
              <CheckCircleIcon className="h-4 w-4 text-[var(--color-valid)] shrink-0" />
              <div className="min-w-0">
                <span className="block text-sm font-bold tabular-nums text-[var(--color-ink)]">
                  {number(summary.total_matched)}
                </span>
                <span className="block text-[10px] font-medium text-[var(--color-ink-muted)]">
                  Pasangan Matched
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2 rounded-lg bg-[var(--color-warning-soft)]/60 border border-[var(--color-warning)]/20 px-3 py-2">
              <ExclamationTriangleIcon className="h-4 w-4 text-[var(--color-warning)] shrink-0" />
              <div className="min-w-0">
                <span className="block text-sm font-bold tabular-nums text-[var(--color-ink)]">
                  {number(summary.not_matched)}
                </span>
                <span className="block text-[10px] font-medium text-[var(--color-ink-muted)]">
                  Tanpa Pasangan
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2 rounded-lg bg-[var(--color-surface-sunken)] border border-[var(--color-line)] px-3 py-2">
              <ChartBarIcon className="h-4 w-4 text-[var(--color-brand)] shrink-0" />
              <div className="min-w-0">
                <span className="block text-sm font-bold tabular-nums text-[var(--color-ink)]">
                  {number(summary.total_base_keys)}
                </span>
                <span className="block text-[10px] font-medium text-[var(--color-ink-muted)]">
                  Baris Sumber POV
                </span>
              </div>
            </div>

            <div className="flex items-center gap-2 rounded-lg bg-[var(--color-surface-sunken)] border border-[var(--color-line)] px-3 py-2">
              <ScaleIcon className="h-4 w-4 text-[var(--color-ink-muted)] shrink-0" />
              <div className="min-w-0">
                <span className="block text-sm font-bold tabular-nums text-[var(--color-ink)]">
                  {number(summary.matched_diff)}
                </span>
                <span className="block text-[10px] font-medium text-[var(--color-ink-muted)]">
                  Matched dgn Selisih
                </span>
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Outstanding Cards + Variance Table Side-by-Side on XL */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
        {/* Left: Outstanding Cards */}
        <div className="xl:col-span-7 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
            <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--color-ink-muted)]">
              Outstanding dalam Cakupan POV
            </h3>
            <span className="text-[11px] font-medium text-[var(--color-ink-muted)]">
              Nilai dalam IDR
            </span>
          </div>
          <div
            className={`grid grid-cols-1 gap-3 ${
              model.amountCards.length === 3 ? "md:grid-cols-3" : "sm:grid-cols-2"
            }`}
          >
            {model.amountCards.map((card) => {
              const counterpart = card.id === "counterpart";
              const matched = counterpart ? model.internalPOV : !model.internalPOV;
              const short = compactAmount(card.value);
              const title = counterpart
                ? model.counterpart
                : `${labels[card.id.replace("internal-", "")]} Internal`;
              return (
                <div
                  key={card.id}
                  className="min-w-0 rounded-xl border border-[var(--color-line)] bg-[var(--color-surface)] p-4 shadow-2xs hover:border-[var(--color-brand)]/40 transition-colors"
                  aria-label={card.label}
                >
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-1.5">
                    <span className="text-[11px] font-bold uppercase tracking-wider text-[var(--color-ink-muted)]">
                      {title}
                    </span>
                    <span
                      className={`rounded-md px-2 py-0.5 text-[10px] font-semibold ${
                        counterpart
                          ? "bg-[var(--color-valid-soft)] text-[var(--color-valid)]"
                          : "bg-[var(--color-brand-soft)] text-[var(--color-brand)]"
                      }`}
                    >
                      {matched ? "Matched saja" : "Seluruh cakupan"}
                    </span>
                  </div>
                  <div className="flex flex-wrap items-baseline gap-x-1.5">
                    <span className="text-2xl font-bold tracking-tight tabular-nums text-[var(--color-ink)]">
                      {short.amount}
                    </span>
                    {short.unit && (
                      <span className="text-xs font-medium text-[var(--color-ink-muted)]">
                        {short.unit}
                      </span>
                    )}
                  </div>
                  <p className="mt-1.5 text-[11px] font-mono tabular-nums text-[var(--color-ink-muted)] break-all">
                    {rupiah(card.value)}
                  </p>
                </div>
              );
            })}
          </div>
        </div>

        {/* Right: Variance Comparison Table */}
        <div className="xl:col-span-5 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 px-0.5">
            <h3 className="text-xs font-bold uppercase tracking-wider text-[var(--color-ink-muted)]">
              Selisih Perbandingan
            </h3>
            <span className="text-[11px] font-medium text-[var(--color-ink-muted)]">
              {model.direction} (IDR)
            </span>
          </div>
          <div className="overflow-hidden rounded-xl border border-[var(--color-line)] bg-[var(--color-surface)] shadow-2xs">
            <div className="overflow-x-auto">
              <table className="w-full min-w-[340px] text-left text-xs">
                <thead className="bg-[var(--color-surface-sunken)] text-[10px] uppercase tracking-wider text-[var(--color-ink-muted)] border-b border-[var(--color-line)]">
                  <tr>
                    <th className="px-3.5 py-2.5 font-semibold">Basis</th>
                    <th className="px-3.5 py-2.5 font-semibold text-right">
                      Seluruh POV
                    </th>
                    <th className="px-3.5 py-2.5 font-semibold text-right">
                      Khusus Matched
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--color-line)]/70">
                  {model.bases.map((key) => {
                    const all = model.varianceCards.find(
                      (card) => card.id === `variance-${key}`
                    );
                    const matched = matchedByBasis[key];
                    const matchedZero = matched?.value === 0;
                    return (
                      <tr key={key}>
                        <td className="px-3.5 py-3 text-xs font-bold text-[var(--color-brand)]">
                          {labels[key]}
                        </td>
                        <td className="px-3.5 py-3 text-xs sm:text-sm font-mono font-semibold tabular-nums text-right text-[var(--color-ink)]">
                          {all?.value == null ? "-" : formatAmount(all.value)}
                        </td>
                        <td
                          className={`px-3.5 py-3 text-xs sm:text-sm font-mono font-bold tabular-nums text-right ${
                            matched?.value == null
                              ? "text-[var(--color-ink-muted)]"
                              : matchedZero
                                ? "text-[var(--color-valid)]"
                                : "text-[var(--color-warning)]"
                          }`}
                        >
                          {matched?.value == null ? "-" : formatAmount(matched.value)}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {model.matchedCards.length > 0 ? (
              <details className="group border-t border-[var(--color-line)] px-4 py-2.5 text-[11px] bg-[var(--color-surface-sunken)]/40">
                <summary className="cursor-pointer list-none flex items-center justify-between font-semibold text-[var(--color-brand)]">
                  <span>Rincian nominal matched &amp; status pasangan</span>
                  <ChevronDownIcon className="h-3.5 w-3.5 transition-transform group-open:rotate-180" />
                </summary>
                <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
                  {model.matchedCards.map((card) => (
                    <div
                      key={card.id}
                      className="rounded-lg border border-[var(--color-line)] bg-[var(--color-surface)] p-3 space-y-1.5 text-[var(--color-ink-muted)]"
                    >
                      <p className="font-bold text-[var(--color-brand)]">
                        {labels[card.id.replace("matched-", "")]}
                      </p>
                      <div className="flex justify-between gap-2">
                        <span>Internal matched</span>
                        <strong className="font-mono font-semibold tabular-nums text-[var(--color-ink)]">
                          {rupiah(card.internal)}
                        </strong>
                      </div>
                      <div className="flex justify-between gap-2">
                        <span>{model.counterpart} matched</span>
                        <strong className="font-mono font-semibold tabular-nums text-[var(--color-ink)]">
                          {rupiah(card.counterpart)}
                        </strong>
                      </div>
                      <p className="pt-1 border-t border-[var(--color-line)]/60 text-[10px]">
                        Exact {number(card.exact)} | Selisih {number(card.different)} | Belum ternilai {number(card.unvalued)}
                      </p>
                    </div>
                  ))}
                </div>
                <p className="mt-2.5 text-[10px] text-[var(--color-ink-muted)]">
                  Tiap baris sumber dihitung sekali meskipun memiliki beberapa pasangan.
                </p>
              </details>
            ) : (
              <p className="border-t border-[var(--color-line)] px-4 py-2.5 text-[11px] text-[var(--color-ink-muted)]">
                Subtotal matched belum tersedia pada hasil ini.
              </p>
            )}
          </div>
        </div>
      </div>

      <p className="text-[11px] text-[var(--color-ink-muted)] px-0.5">
        Ringkasan dihitung dari seluruh hasil dalam cakupan (bukan hanya baris preview). Tanda (-) berarti belum dapat dihitung. NET dan OURLOSS tidak dijumlahkan.
      </p>
    </section>
  );
}

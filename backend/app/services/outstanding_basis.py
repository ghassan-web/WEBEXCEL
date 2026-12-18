"""Basis nominal untuk preview OSCLN terhadap SEDAN atau InfoPack."""
from fastapi import HTTPException


BASIS_LABELS = {"net": "Net", "ourloss": "Our Loss"}
TRIAL_YEAR = 2026


def selected_basis(payload, default):
    basis = payload.get("internal_basis", default)
    if basis not in ("net", "ourloss", "both"):
        raise HTTPException(status_code=422, detail="Pilih basis internal Net, Our Loss, atau Keduanya.")
    return basis


def require_basis_columns(basis, columns):
    required = BASIS_LABELS if basis == "both" else (basis,)
    missing = [BASIS_LABELS[key] for key in required if not columns.get(key)]
    if missing:
        raise HTTPException(status_code=422, detail="Kolom OSCLN belum tersedia untuk: " + ", ".join(missing))


def add_trial_filter(clauses, params, periods, columns, quote):
    if not any(year == TRIAL_YEAR for year, _ in periods):
        return
    if not columns.get("os_doc"):
        raise HTTPException(status_code=422, detail="Kolom os_doc diperlukan untuk uji pengecualian MC1 pada 2026.")
    year = quote(columns["year"])
    doc = quote(columns["os_doc"])
    clauses.append(f"(CAST({year} AS INTEGER) <> :mc1_trial_year OR {doc} <> :mc1_trial_doc)")
    params.update(mc1_trial_year=TRIAL_YEAR, mc1_trial_doc="MC1")


def reconcile_bases(internal, basis, reconcile):
    """Use identical source rows and matching order for each amount basis."""
    keys = ("net", "ourloss") if basis == "both" else (basis,)
    outcomes = {}
    for key in keys:
        rows = [{**row, "outstanding": row.get(key)} for row in internal]
        outcomes[key] = reconcile(rows)
    result = outcomes[keys[0]]
    measures = {
        "outstanding_internal": "total_master_outstanding",
        "outstanding_internal_idr": "total_master_outstanding_idr",
        "selisih": "total_variance",
        "selisih_idr": "total_variance_idr",
    }
    totals = {}
    basis_summaries = {}
    for key, outcome in outcomes.items():
        basis_summaries[key] = {name:outcome['summary'].get(name) for name in ('matched_exact','matched_diff','matched_unvalued','total_master_outstanding_idr','total_cedant_outstanding_idr','total_variance_idr','matched_totals')}
        # Match identity and row order depend only on the matching fields, not amounts.
        for target, source in zip(result["rows"], outcome["rows"], strict=True):
            for field in measures:
                target["base_row"][f"{field}_{key}"] = source["base_row"][field]
        for field, summary_field in measures.items():
            totals[f"{field}_{key}"] = outcome["summary"][summary_field]
    result["base_columns"] = [
        alias for field in result["base_columns"]
        for alias in ([f"{field}_{key}" for key in keys] if field in measures else [field])
    ]
    result["summary"].update(
        internal_basis=basis, primary_basis=keys[0], basis_totals=totals, basis_summaries=basis_summaries,
    )
    return result

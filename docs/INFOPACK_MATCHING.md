# Matching InfoPack

Web reads existing PostgreSQL connections. It does not invoke SAS. The standalone
`backend/scripts/infopack_custom_match.sas` implements the same matching and
valuation contract for SAS Compute inputs standardized from original source data.
No SAS server/credentials/execution API is configured by this change.

## Web

Restart backend, select either InfoPack POV in OSCLN Reconciliation, choose a
per-cedant InfoPack result table, reporting period and uploaded InfoPack type.
Loss Ref is mandatory. Extra mapped fields are combined with AND. Cedant and
reporting period always scope the join. OSCLN tty5 is also constrained if present.
Every selected-POV source row remains visible. Blank/placeholder keys never match.
Sources are read-only; Bandingkan Data produces an in-memory preview, no writes.
Update Data Matching remains disabled, consistent with field-based OS Cedant preview.

Flow: InfoPack.loss_ref = OSCLN.loss_ref, then OSCLN.refcode = treaty.trt_code.
Treaty code must identify exactly one returned record. Duplicates are flagged,
never resolved with LIMIT 1 or an arbitrary latest date. Configure/enrich the
contract key before valuing ambiguous codes. Only the relevant referenced codes
are fetched in batches. The connection is the existing fsi_db connection.

## Configuration (append to existing .env yourself)

```dotenv
FSI_TREATY_SCHEMA=clickhouse
FSI_TREATY_TABLE=treaty
FSI_TREATY_CODE_COLUMN=trt_code
FSI_TREATY_SHARE_COLUMN=trt_snd_shr
FSI_TREATY_KIND_COLUMN=
FSI_INFOPACK_OUTSTANDING_COLUMN=ourloss
```

Existing `.env` was not read or replaced. `.env.example` contains only these new
non-secret settings if no example previously existed. Do not replace a working
`.env` with this example. Existing FSI connection credentials stay unchanged.

With blank KIND_COLUMN, available recognized name/description/type columns are
combined. QS/QTS/QUOTA SHARE/Q SHARE and SURPLUS/SPL descriptions identify the
component. Generic PR/NP alone or unrecognized abbreviations do not identify it.
Set KIND_COLUMN to the exact verified descriptive field if auto-discovery cannot
identify a type. A description containing both QS and Surplus remains ambiguous.
XOL is recognized but deliberately not valued by this proportional engine.

`trt_snd_shr` is explicitly percentage points: 10 = 10%, 0.1 = 0.1%.
Valid share is inclusive 0..100. No auto-detection of fraction-vs-percent units.
Confirm this unit against source definitions before using the output operationally.
The default internal amount is ourloss. Confirm that it represents RIU outstanding
before retrosession. It can be changed explicitly; existing OS Cedant NET behavior
is unchanged. No automatic choice between ourloss and net.

## Valuation and identity

RIU InfoPack = selected Surplus/QS outstanding × treaty share / 100.
Both components on one source claim are separate legs. A component mapped to
several distinct contracts/shares is flagged ALOKASI_TREATY_AMBIGU, not multiplied
across contracts. Shares, missing treaties/types, missing nominal or ambiguous FX
remain NULL, never zero. Zero nominal/share is a valid real zero.
Loss Ref is not a unique source-row ID. Flags count internal row identity once and
InfoPack row + component + contract identity once. Both counters prevent pair
inflation; only the POV flag_hitung is exposed in the template.

Native selisih is POV source contribution minus counterpart contribution and is
available only for equal nonblank currencies. Internal → InfoPack is internal minus
RIU InfoPack; reverse POV reverses the sign. IDR compares each side after conversion.
IDR currency rate = 1. Internal uses its own positive OS rate. InfoPack uses a unique
positive internal rate for the same currency/reporting period; ambiguous FX is held.
Raw nominal fields remain repeated for traceability; do not sum them directly.
Missing calculations block total_variance(_idr), avoiding misleading partial totals.

## SAS

Upload the `.sas` script into SAS Studio. Submit it to define `%infopack_match`.
Provide the three standardized input datasets listed at the top of the script.
Use existing authorized SAS LIBNAME connections or uploaded source files; this
macro does not connect itself using the web `.env`.

```sas
%infopack_match(internal=work.internal_standard,
 infopack=work.infopack_standard,treaty=work.treaty_standard,
 fields=loss_ref,pov=internal_vs_infopack,
 amount_col=ourloss,out=work.internal_ke_infopack);
%infopack_match(internal=work.internal_standard,
 infopack=work.infopack_standard,treaty=work.treaty_standard,
 fields=loss_ref class_code dol,pov=infopack_vs_internal,
 amount_col=ourloss,out=work.infopack_ke_internal);
```

The SAS macro outputs the template columns and status_perhitungan. Technical
counter detail is in WORK._IM_RESULT; totals are in WORK.INFOPACK_MATCH_TOTALS.
No live SAS runtime was available during implementation; run the supplied demo
checks on your SAS runtime before operational use.

/* InfoPack proportional reconciliation, SAS Compute reference.
   Web uses the equivalent read-only Python/SQL implementation, NOT a SAS job.
   No credentials, LIBNAME statements, or permanent source updates in this file.

   Standardize inputs before calling (unmatched source data, NOT prior match output):
   INTERNAL: unique numeric source_id; cedant_code = reconciliation scope;
     cedant_name, year, month, loss_ref (CHARACTER), class_code, dol (SAS date),
     insured, currency, ourloss (numeric; configurable amount_col), os_rate,
     broker, refcode. Apply os_year/os_month AND tty5 and cedant/broker scope upstream.
   INFOPACK: unique numeric source_id; SAME scoped cedant_code/year/month;
     cedant_name, loss_ref CHARACTER, class_code, dol SAS date, insured, currency,
     surplus_outstanding, qs_outstanding numeric; table_name,
     keterangan_loss_ref, surplus_outstanding_header, qs_outstanding_header.
   TREATY: trt_code CHARACTER, trt_snd_shr numeric (10 means 10%, NOT 0.10),
     treaty_kind_raw CHARACTER from a verified treaty name/type description.
   Filter InfoPack by uploaded proportional/non-proportional file type upstream.
   XOL is explicitly not valued by this proportional Surplus/QS algorithm.
   COB aliases must already be standardized on both sides (no guessed PROPERTY code).
   Internal amount_col=ourloss is configurable and must be confirmed with data owner.
   SAS runtime execution is required to validate this script in your SAS environment.
*/
%macro infopack_match(internal=,infopack=,treaty=,fields=loss_ref,
                     pov=infopack_vs_internal,amount_col=ourloss,
                     out=work.infopack_match_preview,max_pairs=250000);
 %local n j f side direction columns bad_i bad_e pair_count seen;
 %let seen=_initial_;
 %let n=%sysfunc(countw(&fields));
 %if &pov ne internal_vs_infopack and &pov ne infopack_vs_internal %then %do;
  %put ERROR: Unsupported InfoPack POV.;%return;
 %end;
 %if %sysfunc(findw(&fields,loss_ref))=0 %then %do;
  %put ERROR: Loss Ref is required for InfoPack reconciliation.;%return;
 %end;
 %do j=1 %to &n;
  %let f=%scan(&fields,&j);
  %if %sysfunc(findw(&seen,&f))>0 %then %do;
   %put ERROR: Duplicate matching field &f.;%return;
  %end;
  %let seen=&seen &f;
  %if %sysfunc(findw(loss_ref class_code dol insured currency cedant_name,&f))=0 %then %do;
   %put ERROR: Unsupported matching field &f.;%return;
  %end;
 %end;
 proc sql noprint;
  select count(*)-count(distinct source_id)+coalesce(sum(missing(source_id)),0) into :bad_i trimmed from &internal;
  select count(*)-count(distinct source_id)+coalesce(sum(missing(source_id)),0) into :bad_e trimmed from &infopack;
 quit;
 %if &bad_i>0 or &bad_e>0 %then %do;
  %put ERROR: Source IDs must be unique nonmissing numeric row identities.;%return;
 %end;
 %do side=1 %to 2;
  data work._im_&side;
   %if &side=1 %then %do;set &internal;outstanding=&amount_col;%end;
   %else %do;set &infopack;%end;
   length key_1-key_&n $1024 _scope $256;
   _scope=lowcase(compbl(strip(cedant_code)));
   _valid=not missing(source_id) and not missing(_scope) and 1900<=year and year<=9999 and 1<=month and month<=12;
   %do j=1 %to &n;
    %let f=%scan(&fields,&j);
    %if &f=dol %then %do;if not missing(dol) then key_&j=put(dol,yymmdd10.);else key_&j='';%end;
    %else %do;key_&j=lowcase(compbl(strip(vvaluex("&f"))));%end;
    if key_&j in ('','-','null','none','nan','nat') then _valid=0;
    %if &f=loss_ref %then %do;
     if compress(key_&j,,'kad') in ('0','na','nil','tba','tbc','various','total','pleaseadvise','asattached','claimno','refno','documentnumber') then _valid=0;
    %end;
   %end;
   if upcase(strip(currency))='IDR' then os_rate=1;
   if os_rate<=0 then os_rate=.;
  run;
 %end;
 data work._im_t;
  set &treaty;
  length _code $256 treaty_kind $12;
  _code=lowcase(strip(trt_code));
  _is_qs=prxmatch('/\b(QS|QTS|QUOTA\s+SHARE|Q\s+SHARE)\b/i',strip(treaty_kind_raw))>0;
  _is_spl=prxmatch('/\b(SURPLUS|SPL)\b/i',strip(treaty_kind_raw))>0;
  _is_xol=prxmatch('/\b(XOL|XL|EXCESS\s+OF\s+LOSS)\b/i',strip(treaty_kind_raw))>0;
  treaty_kind='';
  if _is_xol then treaty_kind='XOL';
  else if _is_qs and not _is_spl then treaty_kind='QS';
  else if _is_spl and not _is_qs then treaty_kind='SURPLUS';
  if not missing(_code);
 run;
 proc sql;
  create table work._im_unique_t as
  select _code,count(*) as treaty_count,
   case when count(*)=1 then max(trt_snd_shr) else . end as treaty_share_percent,
   case when count(*)=1 then max(treaty_kind) else '' end as treaty_kind length=12
  from work._im_t group by _code;
  create table work._im_rates as
  select year,month,lowcase(strip(currency)) as _currency length=32,
   count(distinct os_rate) as rate_count,
   case when count(distinct os_rate)=1 then max(os_rate) else . end as rate
  from work._im_1 where os_rate>0 and not missing(currency) group by year,month,calculated _currency;
  create table work._im_pairs0 as
  select i.source_id as internal_id,p.source_id as infopack_id,p.table_name,
   i.cedant_name as cedant_name_internal,p.cedant_name as cedant_name_infopack,
   i.loss_ref as loss_ref_internal,p.loss_ref as loss_ref_infopack,
   i.class_code as cob_internal,p.class_code as cob_infopack,
   i.dol as dol_internal format=yymmdd10.,p.dol as dol_infopack format=yymmdd10.,
   i.insured as insured_internal,p.insured as insured_infopack,
   i.currency as currency_internal,p.currency as currency_infopack,
   i.outstanding as outstanding_internal,p.surplus_outstanding as surplus_infopack,
   p.qs_outstanding as qs_infopack,i.year as _iyear,i.month as _imonth,
   p.year as _eyear,p.month as _emonth,i.broker as broker_internal,
   i.refcode as treaty_code,i.os_rate,p.keterangan_loss_ref,
   p.surplus_outstanding_header,p.qs_outstanding_header,
   case when not missing(i.source_id) and not missing(p.source_id)
    then 'MATCHING' else 'NOT MATCHING' end as flag_match length=12
  %if &pov=internal_vs_infopack %then %do;from work._im_1 i left join work._im_2 p%end;
  %else %do;from work._im_2 p left join work._im_1 i%end;
  on i._valid=1 and p._valid=1 and i._scope=p._scope and i.year=p.year and i.month=p.month
   %do j=1 %to &n;and i.key_&j=p.key_&j %end;
  ;
  select count(*) into :pair_count trimmed from work._im_pairs0;
 quit;
 %if &pair_count>&max_pairs %then %do;
  %put ERROR: Too many candidate pairs. Add matching fields or restrict period.;%return;
 %end;
 proc sql;
  create table work._im_pairs as
  select a.*,t.treaty_count,t.treaty_kind,t.treaty_share_percent,r.rate as _rate_e
  from work._im_pairs0 a left join work._im_unique_t t
   on not missing(a.treaty_code) and lowcase(strip(a.treaty_code))=t._code
  left join work._im_rates r on a._eyear=r.year and a._emonth=r.month
   and lowcase(strip(a.currency_infopack))=r._currency;
  create table work._im_alloc as
  select infopack_id,treaty_kind,count(distinct lowcase(strip(treaty_code))) as contracts
  from work._im_pairs where not missing(infopack_id) and treaty_kind in ('SURPLUS','QS')
  group by infopack_id,treaty_kind;
  create table work._im_pairs_alloc as
  select a.*,b.contracts from work._im_pairs a left join work._im_alloc b
   on a.infopack_id=b.infopack_id and a.treaty_kind=b.treaty_kind;
 quit;
 data work._im_pairs;
  set work._im_pairs_alloc;
  length _leg $600 status_perhitungan $40 keterangan_os $1024 catatan $1024
    periode_internal periode_infopack $7;
  if not missing(infopack_id) then _leg=catx('|',put(infopack_id,best32.),coalescec(treaty_kind,'UNKNOWN'),lowcase(strip(treaty_code)));
  if nmiss(_iyear,_imonth)=0 then periode_internal=catx(' ',put(_imonth,z2.),put(_iyear,4.));
  if nmiss(_eyear,_emonth)=0 then periode_infopack=catx(' ',put(_emonth,z2.),put(_eyear,4.));
  status_perhitungan='SIAP_DIHITUNG';_source=.;
  if flag_match ne 'MATCHING' then status_perhitungan='KLAIM_TIDAK_DITEMUKAN';
  else if missing(treaty_code) then status_perhitungan='REFCODE_KOSONG';
  else if missing(treaty_count) then status_perhitungan='TREATY_TIDAK_DITEMUKAN';
  else if treaty_count>1 then status_perhitungan='TREATY_AMBIGU';
  else if treaty_kind='XOL' then status_perhitungan='XOL_BELUM_DIDUKUNG';
  else if missing(treaty_kind) then status_perhitungan='JENIS_TREATY_BELUM_JELAS';
  else if missing(treaty_share_percent) then status_perhitungan='SHARE_BELUM_TERSEDIA';
  else if treaty_share_percent<0 or treaty_share_percent>100 then status_perhitungan='SHARE_TIDAK_VALID';
  if treaty_kind='SURPLUS' then do;_source=surplus_infopack;keterangan_os=catx(' / ','SURPLUS',surplus_outstanding_header);end;
  if treaty_kind='QS' then do;_source=qs_infopack;keterangan_os=catx(' / ','QS',qs_outstanding_header);end;
  if status_perhitungan='SIAP_DIHITUNG' and missing(_source) then status_perhitungan='NILAI_INFOPACK_BELUM_TERSEDIA';
  if contracts>1 then status_perhitungan='ALOKASI_TREATY_AMBIGU';
  if status_perhitungan='SIAP_DIHITUNG' then outstanding_infopack=_source*treaty_share_percent/100;
  else outstanding_infopack=.;
  if upcase(strip(currency_internal))='IDR' then os_rate=1;
  if upcase(strip(currency_infopack))='IDR' then _rate_e=1;
  outstanding_internal_idr=outstanding_internal*os_rate;
  outstanding_infopack_idr=outstanding_infopack*_rate_e;
 run;
 proc sort data=work._im_pairs;by internal_id _leg;run;
 data work._im_pairs;set work._im_pairs;by internal_id;
  _count_i=first.internal_id and not missing(internal_id);
 run;
 proc sort data=work._im_pairs;by _leg internal_id;run;
 data work._im_result;
  set work._im_pairs;by _leg;
  _count_e=first._leg and not missing(_leg);
  %if &pov=internal_vs_infopack %then %do;flag_hitung=_count_i;%let direction=1;%end;
  %else %do;flag_hitung=_count_e;%let direction=-1;%end;
  _i=0;_e=0;_iid=0;_eid=0;
  if _count_i then do;_i=outstanding_internal;_iid=outstanding_internal_idr;end;
  if _count_e then do;_e=outstanding_infopack;_eid=outstanding_infopack_idr;end;
  selisih=.;selisih_idr=.;catatan='';
  if status_perhitungan='SIAP_DIHITUNG' then do;
   if not missing(currency_internal) and lowcase(strip(currency_internal))=lowcase(strip(currency_infopack)) and nmiss(_i,_e)=0 then selisih=&direction*(_i-_e);
   if nmiss(_iid,_eid)=0 then selisih_idr=&direction*(_iid-_eid);
   if missing(selisih_idr) then catatan='Nominal atau kurs per currency/periode belum tersedia atau ambigu';
  end;
  else catatan=status_perhitungan;
  if lowcase(strip(currency_internal)) ne lowcase(strip(currency_infopack)) or missing(currency_internal) or missing(currency_infopack) then
   catatan=catx('; ',catatan,'Currency berbeda/kosong: selisih nominal asli tidak dihitung');
  match_id=_n_;match_at=datetime();format match_at datetime20.
   surplus_infopack qs_infopack outstanding_internal outstanding_infopack
   outstanding_internal_idr outstanding_infopack_idr selisih selisih_idr comma22.2;
 run;
 %let columns=match_id,table_name;
 %do side=1 %to 2;
  %if (&pov=internal_vs_infopack and &side=1) or (&pov=infopack_vs_internal and &side=2) %then %do;
   %let columns=&columns,cedant_name_internal,loss_ref_internal,cob_internal,dol_internal,insured_internal,currency_internal,outstanding_internal,periode_internal;
  %end;
  %else %do;
   %let columns=&columns,cedant_name_infopack,loss_ref_infopack,cob_infopack,dol_infopack,insured_infopack,currency_infopack,surplus_infopack,qs_infopack,outstanding_infopack,periode_infopack;
  %end;
 %end;
 %let columns=&columns,broker_internal,treaty_code,treaty_share_percent,keterangan_loss_ref,keterangan_os,os_rate;
 %if &pov=internal_vs_infopack %then %let columns=&columns,outstanding_internal_idr,outstanding_infopack_idr;
 %else %let columns=&columns,outstanding_infopack_idr,outstanding_internal_idr;
 %let columns=&columns,flag_match,match_at,flag_hitung,selisih,selisih_idr,status_perhitungan;
 proc sql;
  create table &out as select &columns from work._im_result;
  create table work.infopack_match_totals as
   select case when count(*)=0 then 0
    when sum(missing(selisih))=0 and count(distinct lowcase(coalescec(currency_internal,currency_infopack)))<=1
     then sum(selisih) else . end as total_selisih format=comma22.2,
    case when count(*)=0 then 0 when sum(missing(selisih_idr))=0 then sum(selisih_idr) else . end
     as total_selisih_idr format=comma22.2,
    sum(status_perhitungan ne 'SIAP_DIHITUNG') as belum_bisa_dihitung
   from work._im_result;
 quit;
%mend;

/* Example invocation after preparing standardized source datasets:
%infopack_match(internal=work.internal_standard,infopack=work.infopack_standard,
 treaty=work.treaty_standard,fields=loss_ref,pov=internal_vs_infopack,
 amount_col=ourloss,out=work.internal_ke_infopack);
%infopack_match(internal=work.internal_standard,infopack=work.infopack_standard,
 treaty=work.treaty_standard,fields=loss_ref class_code dol,pov=infopack_vs_internal,
 amount_col=ourloss,out=work.infopack_ke_internal);

Prepare treaty_standard example (replace verified kind column as needed):
data work.treaty_standard;
 set FSI.treaty(keep=trt_code trt_snd_shr trt_name);
 length treaty_kind_raw $1024;
 treaty_kind_raw=trt_name;
run;
Raw outstanding values repeat on pair rows. Use flags and computed selisih,
not SUM(raw outstanding). Both source counters remain in WORK._IM_RESULT.
*/

/* SAS Compute reference, output layout follows CONTOH_MATCH_CEDANT_INTERNAL_TERBARU.xlsx.
   Web executes its SQL/Python engine; this macro is not invoked by the web server.
   Inputs must be standardized BEFORE matching, not pre-matched result CSVs.
   Both: unique numeric source_id, cedant_code (same reconciliation scope), year,
   month, loss_ref CHARACTER, class_code, dol (SAS date), insured, currency,
   cedant_name, outstanding (numeric), os_rate (numeric).
   Internal outstanding = NET; cedant outstanding comes from its field mapping.
   Optional metadata: table_name, broker, keterangan_loss_ref, keterangan_os.
   Cedant os_rate is looked up from internal by period/currency before this macro;
   missing/ambiguous rates must remain missing. IDR = 1. Scope inputs by cedant,
   os_year/os_month and tty5 where available. Normalize COB using the class master.
   Only temporary WORK data/views are created. Not tested on a live SAS server.
*/
%macro os_cedant_match(internal=,cedant=,fields=loss_ref,pov=cedant_vs_internal);
 %local n j f direction side columns;
 %let n=%sysfunc(countw(&fields));
 %if &n=0 %then %do;%put ERROR: Select at least one matching field.;%return;%end;
 %if &pov ne cedant_vs_internal and &pov ne internal_vs_cedant %then %do;
  %put ERROR: Unknown POV.;%return;
 %end;
 %do j=1 %to &n;
  %let f=%scan(&fields,&j);
  %if %sysfunc(findw(loss_ref class_code dol insured currency cedant_name,&f))=0 %then %do;
   %put ERROR: Invalid field &f.;%return;
  %end;
 %end;
 %do side=1 %to 2;
  data work._cm_&side;
   %if &side=1 %then %do;set &internal;%end;
   %else %do;set &cedant;%end;
   length key_1-key_&n $1024 _cm_table $128 _cm_name _cm_insured _cm_broker $1024
     _cm_ref _cm_refnote _cm_osnote $1024 _cm_cob $256 _cm_currency $32 _cm_period $7;
   _cm_table=strip(vvaluex('table_name'));
   if substr(_cm_table,1,19)='webos_claim_cedant_' then _cm_table=substr(_cm_table,20);
   _cm_name=strip(vvaluex('cedant_name'));_cm_ref=strip(vvaluex('loss_ref'));
   _cm_cob=strip(vvaluex('class_code'));_cm_insured=strip(vvaluex('insured'));
   _cm_broker=strip(vvaluex('broker'));_cm_currency=strip(vvaluex('currency'));
   _cm_refnote=strip(vvaluex('keterangan_loss_ref'));_cm_osnote=strip(vvaluex('keterangan_os'));
   if nmiss(year,month)=0 then _cm_period=catx(' ',put(month,z2.),put(year,4.));
   _valid=not missing(source_id) and not missing(cedant_code) and not missing(year) and not missing(month);
   %do j=1 %to &n;
    %let f=%scan(&fields,&j);
    %if &f=dol %then %do;
     if not missing(dol) then key_&j=put(dol,yymmdd10.);else key_&j='';
    %end;
    %else %do;key_&j=upcase(compbl(strip(vvaluex("&f"))));%end;
    if key_&j in ('','-','NULL','NONE','NAN') then _valid=0;
    %if &f=loss_ref %then %do;
     if compress(key_&j,,'kad') in ('0','NA','NIL','TBA','TBC','VARIOUS','TOTAL','PLEASEADVISE','ASATTACHED','CLAIMNO','REFNO','DOCUMENTNUMBER') then _valid=0;
    %end;
   %end;
   if upcase(strip(currency))='IDR' then os_rate=1;
   if os_rate<=0 then os_rate=.;
   _idr=outstanding*os_rate;
  run;
 %end;
 proc sql;
  create table work._cm_pairs as
  select i.source_id as internal_id,c.source_id as cedant_id,
   coalescec(c._cm_table,i._cm_table) as table_name length=128,
   i._cm_name as cedant_name_internal,c._cm_name as cedant_name_cedant,
   i._cm_ref as loss_ref_internal,c._cm_ref as loss_ref_cedant,
   i._cm_cob as cob_internal,c._cm_cob as cob_cedant,
   i.dol as dol_internal format=yymmdd10.,c.dol as dol_cedant format=yymmdd10.,
   i._cm_insured as insured_internal,c._cm_insured as insured_cedant,
   i._cm_currency as currency_internal,c._cm_currency as currency_cedant,
   i.outstanding as outstanding_internal,c.outstanding as outstanding_cedant,
   i._cm_period as periode_internal,c._cm_period as periode_cedant,
   i._cm_broker as broker_internal,c._cm_refnote as keterangan_loss_ref,c._cm_osnote as keterangan_os,
   coalesce(i.os_rate,c.os_rate) as os_rate,
   i._idr as outstanding_internal_idr,c._idr as outstanding_cedant_idr,
   case when not missing(i.source_id) and not missing(c.source_id)
    then 'MATCHING' else 'NOT MATCHING' end as flag_match length=12
  %if &pov=internal_vs_cedant %then %do;from work._cm_1 i left join work._cm_2 c%end;
  %else %do;from work._cm_2 c left join work._cm_1 i%end;
  on i._valid=1 and c._valid=1 and upcase(strip(i.cedant_code))=upcase(strip(c.cedant_code))
   and i.year=c.year and i.month=c.month
   %do j=1 %to &n;and i.key_&j=c.key_&j %end;
  ;
 quit;
 /* Technical counters for each source identity prevent many-to-many inflation.
    The output exposes only the POV's flag_hitung. Loss ref is not the row ID. */
 proc sort data=work._cm_pairs;by internal_id cedant_id;run;
 data work._cm_pairs;set work._cm_pairs;by internal_id;
  _count_i=first.internal_id and not missing(internal_id);
 run;
 proc sort data=work._cm_pairs;by cedant_id internal_id;run;
 data work._cm_result;
  set work._cm_pairs;by cedant_id;
  _count_c=first.cedant_id and not missing(cedant_id);
  %if &pov=internal_vs_cedant %then %do;flag_hitung=_count_i;%let direction=1;%end;
  %else %do;flag_hitung=_count_c;%let direction=-1;%end;
  _i=0;_c=0;_iid=0;_cid=0;
  if _count_i then do;_i=outstanding_internal;_iid=outstanding_internal_idr;end;
  if _count_c then do;_c=outstanding_cedant;_cid=outstanding_cedant_idr;end;
  if missing(internal_id) or missing(cedant_id) or
    (not missing(currency_internal) and upcase(strip(currency_internal))=upcase(strip(currency_cedant))) then
   selisih=&direction*(_i-_c);
  else selisih=.;
  selisih_idr=&direction*(_iid-_cid);
  match_id=_n_;match_at=datetime();format match_at datetime20. selisih selisih_idr comma22.2;
 run;
 /* Exact column order, POV first. Raw amounts stay unchanged on repeated pairs. */
 %let columns=match_id,table_name;
 %do side=1 %to 2;
  %if (&pov=internal_vs_cedant and &side=1) or (&pov=cedant_vs_internal and &side=2) %then %let f=internal;
  %else %let f=cedant;
  %let columns=&columns,cedant_name_&f,loss_ref_&f,cob_&f,dol_&f,insured_&f,currency_&f,outstanding_&f,periode_&f;
 %end;
 %let columns=&columns,broker_internal,keterangan_loss_ref,keterangan_os,os_rate;
 %if &pov=internal_vs_cedant %then %let columns=&columns,outstanding_internal_idr,outstanding_cedant_idr;
 %else %let columns=&columns,outstanding_cedant_idr,outstanding_internal_idr;
 %let columns=&columns,flag_match,match_at,flag_hitung,selisih,selisih_idr;
 proc sql;
  create view work.os_cedant_match_preview as select &columns from work._cm_result;
 quit;
 proc print data=work.os_cedant_match_preview(obs=100);run;
 /* Global totals use contributions, not repeated raw outstanding values.
    Missing calculations block a misleading partial total. */
 proc sql;
  select case when sum(missing(selisih))=0 and
              count(distinct upcase(coalescec(currency_internal,currency_cedant)))<=1
         then sum(selisih) else . end as total_selisih format=comma22.2,
         case when sum(missing(selisih_idr))=0
         then sum(selisih_idr) else . end as total_selisih_idr format=comma22.2
  from work.os_cedant_match_preview;
 quit;
%mend;
/* Example source shapes are standardized through the same field mapping as web:
%os_cedant_match(internal=work.internal_standard,cedant=work.cedant_standard,
 fields=loss_ref,pov=cedant_vs_internal);
%os_cedant_match(internal=work.internal_standard,cedant=work.cedant_standard,
 fields=class_code dol,pov=internal_vs_cedant);

POV amount 150 matched to 50/40/30 -> flag_hitung 1/0/0,
selisih 100/-40/-30, SUM(selisih)=30.
Do not SUM repeated raw amounts. In one-to-many, use SUM(POV amount*flag_hitung).
Many-to-many requires the technical counters in _cm_result on both sides.
*/

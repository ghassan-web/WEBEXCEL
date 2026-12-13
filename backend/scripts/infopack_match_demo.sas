/* Run infopack_custom_match.sas first, then submit this synthetic WORK-only check. */
data work.internal_standard;
 length cedant_code cedant_name $32 loss_ref class_code currency broker refcode $32 insured $64;
 cedant_code='LB003';cedant_name='ABB';year=2025;month=9;
 loss_ref='CLM001';class_code='NM11';dol='02JAN2023'd;insured='DEMO ONLY';
 currency='IDR';os_rate=1;broker='DIRECT';refcode='TRT-A';
 source_id=1;ourloss=60;output;
 source_id=2;ourloss=35;output;
run;
data work.infopack_standard;
 length cedant_code cedant_name $32 loss_ref class_code currency $32 insured $64
  table_name keterangan_loss_ref surplus_outstanding_header qs_outstanding_header $128;
 cedant_code='LB003';cedant_name='ABB';year=2025;month=9;source_id=1;
 loss_ref='CLM001';class_code='NM11';dol='02JAN2023'd;insured='DEMO ONLY';currency='IDR';
 surplus_outstanding=1000;qs_outstanding=2000;table_name='webos_claim_infopack_demo';
 keterangan_loss_ref='PLA / No';surplus_outstanding_header='SURPLUS';qs_outstanding_header='QS';
run;
data work.treaty_standard;
 length trt_code $32 treaty_kind_raw $128;
 trt_code='TRT-A';trt_snd_shr=10;treaty_kind_raw='FIRE SURPLUS';
run;
%infopack_match(internal=work.internal_standard,infopack=work.infopack_standard,
 treaty=work.treaty_standard,pov=infopack_vs_internal,out=work.demo_infopack_internal);
proc sql noprint;
 select count(*),sum(flag_hitung),sum(selisih_idr) into :demo_rows,:demo_flags,:demo_diff
 from work.demo_infopack_internal;
quit;
%macro assert_demo;
 %if &demo_rows ne 2 or &demo_flags ne 1 or %sysevalf(&demo_diff ne 5) %then
  %put ERROR: InfoPack demo failed. Expected 2 rows, flags total 1, difference +5.;
 %else %put NOTE: PASS InfoPack to internal - 2 rows, flags 1/0, difference +5.;
%mend;
%assert_demo;
%infopack_match(internal=work.internal_standard,infopack=work.infopack_standard,
 treaty=work.treaty_standard,pov=internal_vs_infopack,out=work.demo_internal_infopack);
proc sql noprint;
 select sum(selisih_idr) into :demo_reverse from work.demo_internal_infopack;
quit;
%macro assert_reverse;
 %if %sysevalf(&demo_reverse ne -5) %then %put ERROR: Reverse POV expected -5.;
 %else %put NOTE: PASS Internal to InfoPack - difference -5.;
%mend;
%assert_reverse;

"""Read-only proportional InfoPack reconciliation. No SAS server or database dependency."""
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import re
from .os_cedant_matching import FIELDS, normalized, money, date_key, period


def treaty_kind(value):
    text = re.sub(r'[^a-z0-9]+', ' ', normalized(value)).strip()
    qs = bool(re.search(r'\b(qs|qts|quota share|q share)\b', text))
    surplus = bool(re.search(r'\b(surplus|spl)\b', text))
    xol = bool(re.search(r'\b(xol|xl|excess of loss)\b', text))
    if xol: return 'XOL'
    if qs and not surplus: return 'QS'
    if surplus and not qs: return 'SURPLUS'
    return None


def result_columns(pov):
    internal = ['cedant_name_internal','loss_ref_internal','cob_internal','dol_internal',
                'insured_internal','currency_internal','outstanding_internal','periode_internal']
    external = ['cedant_name_infopack','loss_ref_infopack','cob_infopack','dol_infopack',
                'insured_infopack','currency_infopack','surplus_infopack','qs_infopack',
                'outstanding_infopack','periode_infopack']
    sides = ['internal','infopack'] if pov == 'internal_vs_infopack' else ['infopack','internal']
    return ['match_id','table_name',*(internal+external if sides[0]=='internal' else external+internal),
            'broker_internal','treaty_code','treaty_share_percent','keterangan_loss_ref','keterangan_os','os_rate',
            *[f'outstanding_{s}_idr' for s in sides], 'flag_match','match_at','flag_hitung',
            'selisih','selisih_idr','status_perhitungan']


def validate_match_fields(fields):
    if (
        not isinstance(fields, list)
        or not fields
        or any(not isinstance(field, str) or field not in FIELDS for field in fields)
        or len(fields) != len(set(fields))
    ):
        raise ValueError('Pilih minimal satu field pencocokan yang valid dan tidak berulang.')


def reconcile_infopack(internal, infopack, treaties, fields, pov, *, class_aliases=None, limit=1000, max_pairs=250000):
    if pov not in {'internal_vs_infopack','infopack_vs_internal'}: raise ValueError('POV InfoPack tidak dikenal.')
    validate_match_fields(fields)
    aliases = class_aliases or {}
    def key(row):
        p = period(row); scope = normalized(row.get('scope_cedant_code') or row.get('cedant_code'))
        if not p or not scope: return None
        values=[]
        for field in fields:
            value=date_key(row.get(field)) if field=='dol' else normalized(row.get(field))
            if field=='loss_ref' and re.sub(r'[^a-z0-9]','',value) in {'','0','na','nil','tba','tbc','various','total','pleaseadvise','asattached','claimno','refno','documentnumber'}: return None
            if field=='class_code': value=aliases.get(value,value)
            if not value: return None
            values.append(value)
        return (scope,p,*values)
    ii=defaultdict(list);ee=defaultdict(list);tt=defaultdict(list)
    for n,row in enumerate(internal):
        if key(row) is not None: ii[key(row)].append(n)
    for n,row in enumerate(infopack):
        if key(row) is not None: ee[key(row)].append(n)
    for row in treaties:
        if normalized(row.get('code')): tt[normalized(row['code'])].append(row)
    base_internal=pov=='internal_vs_infopack'
    base=internal if base_internal else infopack;other=ee if base_internal else ii
    predicted=sum(max(1,len(other.get(key(r),[]))) if key(r) is not None else 1 for r in base)
    if predicted>max_pairs: raise ValueError(f'Pilihan ini menghasilkan {predicted:,} pasangan. Tambahkan COB/DOL atau persempit periode.')
    pairs=[];allocations=defaultdict(set)
    for b,row in enumerate(base):
        partners=other.get(key(row),[]) if key(row) is not None else []
        for partner in partners or [None]:
            i,e=(b,partner) if base_internal else (partner,b)
            ir=internal[i] if i is not None else None;er=infopack[e] if e is not None else None
            code=ir.get('refcode') if ir else None
            candidates=tt.get(normalized(code),[])
            tr=candidates[0] if len(candidates)==1 else None
            kind=treaty_kind(tr.get('kind')) if tr else None
            share=money(tr.get('share')) if tr else None
            if ir is None or er is None: status='KLAIM_TIDAK_DITEMUKAN'
            elif not normalized(code): status='REFCODE_KOSONG'
            elif not candidates: status='TREATY_TIDAK_DITEMUKAN'
            elif len(candidates)>1: status='TREATY_AMBIGU'
            elif kind=='XOL': status='XOL_BELUM_DIDUKUNG'
            elif kind is None: status='JENIS_TREATY_BELUM_JELAS'
            elif share is None: status='SHARE_BELUM_TERSEDIA'
            elif not Decimal(0)<=share<=Decimal(100): status='SHARE_TIDAK_VALID'
            else: status='SIAP_DIHITUNG'
            source='surplus_outstanding' if kind=='SURPLUS' else 'qs_outstanding' if kind=='QS' else None
            source_amount=money(er.get(source)) if er and source else None
            if status=='SIAP_DIHITUNG' and source_amount is None: status='NILAI_INFOPACK_BELUM_TERSEDIA'
            if er and kind in {'SURPLUS','QS'}:
                allocations[(e,kind)].add((normalized(code),share))
            pairs.append({'i':i,'e':e,'code':code,'kind':kind,'share':share,'status':status,'source':source,'amount':source_amount})
    # A component cannot silently be reused across different contracts/shares.
    # Both QS and Surplus on one claim are separate legitimate components.
    for pair in pairs:
        if len(allocations.get((pair['e'],pair['kind']),set()))>1:
            pair['status']='ALOKASI_TREATY_AMBIGU'
    rates=defaultdict(set)
    for row in internal:
        rate=money(row.get('os_rate'));p=period(row);currency=normalized(row.get('currency'))
        if p and currency and rate is not None and rate>0: rates[(p,currency)].add(rate)
    def rate_for(row, own=False):
        if not row: return None
        currency=normalized(row.get('currency'))
        if currency=='idr': return Decimal(1)
        if not currency: return None
        if own:
            own_rate=money(row.get('os_rate'))
            if own_rate is not None and own_rate>0: return own_rate
        options=rates.get((period(row),currency),set())
        return next(iter(options)) if len(options)==1 else None
    def convert(amount,rate): return amount*rate if amount is not None and rate is not None else None
    def number(value): return float(value) if value is not None else None
    def shown(row,field): return row.get(field) if row else None
    seen_i=set();seen_e=set();matched_bases=set();results=[];timestamp=datetime.now(timezone.utc).isoformat()
    total_delta=Decimal(0);total_idr=Decimal(0);raw_complete=True;idr_complete=True
    matched_delta_idr=Decimal(0);matched_idr_complete=True
    statuses=defaultdict(int);matched=exact=diff=unvalued=0
    counted_i={};counted_e={};matched_counted_i={};matched_counted_e={};raw_currencies=set()
    for pair in pairs:
        i,e=pair['i'],pair['e'];ir=internal[i] if i is not None else None;er=infopack[e] if e is not None else None
        leg=(e,pair['kind'] or 'UNKNOWN',normalized(pair['code'])) if er else None
        fi=int(ir is not None and i not in seen_i);fe=int(er is not None and leg not in seen_e)
        if ir: seen_i.add(i)
        if er: seen_e.add(leg)
        flag=fi if base_internal else fe
        ia=money(shown(ir,'outstanding'));ea=pair['amount']*pair['share']/100 if pair['status']=='SIAP_DIHITUNG' else None
        ri=rate_for(ir,True);rext=rate_for(er)
        iid=convert(ia,ri);eid=convert(ea,rext)
        ic=normalized(shown(ir,'currency'));ec=normalized(shown(er,'currency'))
        same_currency=bool(ic and ec and ic==ec)
        ready=pair['status']=='SIAP_DIHITUNG'
        direction=1 if base_internal else -1
        delta=direction*((ia if fi else Decimal(0))-(ea if fe else Decimal(0))) if ready and same_currency and ia is not None else None
        delta_idr=direction*((iid if fi else Decimal(0))-(eid if fe else Decimal(0))) if ready and iid is not None and eid is not None else None
        if delta is None: raw_complete=False
        else: total_delta+=delta
        if delta_idr is None: idr_complete=False
        else: total_idr+=delta_idr
        raw_currencies.update(c for c in (ic,ec) if c)
        if fi: counted_i[i]=(ia,iid,ic)
        if fe: counted_e[leg]=(ea,eid,ec)
        ismatch=ir is not None and er is not None
        if ismatch:
            if i not in matched_counted_i: matched_counted_i[i]=(ia,iid,ic)
            if leg not in matched_counted_e: matched_counted_e[leg]=(ea,eid,ec)
            if delta_idr is None: matched_idr_complete=False
            else: matched_delta_idr+=delta_idr
            matched+=1;matched_bases.add(i if base_internal else leg)
            if not ready or ia is None or ea is None or not same_currency: unvalued+=1;match_status='matched_unvalued'
            elif ia==ea: exact+=1;match_status='matched_exact'
            else: diff+=1;match_status='matched_diff'
        else: match_status='only_in_internal' if ir else 'only_in_cedant'
        statuses[pair['status']]+=1
        view={'match_id':len(results)+1,'table_name':shown(er,'table_name') or shown(ir,'table_name') or ''}
        for suffix,row in [('internal',ir),('infopack',er)]:
            for f in ('cedant_name','loss_ref','class_code','dol','insured','currency'):
                view[f'{"cob" if f=="class_code" else f}_{suffix}']=(date_key(shown(row,f)) or None) if f=='dol' else shown(row,f)
            p=period(row) if row else None
            view[f'periode_{suffix}']=f'{p[1]:02d} {p[0]}' if p else None
        view.update(outstanding_internal=number(ia),surplus_infopack=number(money(shown(er,'surplus_outstanding'))),qs_infopack=number(money(shown(er,'qs_outstanding'))),
                    outstanding_infopack=number(ea),broker_internal=shown(ir,'broker'),treaty_code=pair['code'],treaty_share_percent=number(pair['share']),
                    keterangan_loss_ref=shown(er,'keterangan_loss_ref'),keterangan_os=(f"{pair['kind']} / {shown(er,pair['source']+'_header') or pair['source']}" if pair['source'] else None),
                    os_rate=number(ri or rext),outstanding_internal_idr=number(iid),outstanding_infopack_idr=number(eid),
                    flag_match='MATCHING' if ismatch else 'NOT MATCHING',match_at=timestamp,flag_hitung=flag,selisih=number(delta),selisih_idr=number(delta_idr),status_perhitungan=pair['status'])
        notes=[]
        if not ready: notes.append(pair['status'])
        if ir and er and not same_currency: notes.append('Currency berbeda/kosong: selisih nominal asli tidak dihitung')
        if ready and delta_idr is None: notes.append('Nominal atau kurs per currency/periode belum tersedia atau ambigu')
        view['catatan']='; '.join(notes) or None
        results.append({'base_row':view,'compare_row':None,'match_key':str(shown(ir if base_internal else er,'loss_ref') or ''),
                        'flag_match':view['flag_match'],'ketersediaan':'ADA' if ismatch else 'TIDAK ADA','match_status':match_status,
                        'variance':number(delta),'master_outstanding':number(ia),'cedant_outstanding':number(ea),
                        'internal_row_count':int(bool(ir)),'cedant_row_count':int(bool(er)),
                        'diff_type':'changed' if match_status=='matched_diff' else ('matched' if ismatch else ('only_in_a' if ir else 'only_in_b'))})
    def total(values,idr=False):
        items=list(values.values());index=1 if idr else 0
        if any(item[index] is None for item in items): return None
        if not idr and (len({item[2] for item in items})>1 or any(not item[2] for item in items)): return None
        return number(sum((item[index] for item in items),Decimal(0)))
    base_count=len(seen_i) if base_internal else len(seen_e)
    summary={'pov':pov,'pov_label':'Internal → InfoPack' if base_internal else 'InfoPack → Internal','dataset_type':'InfoPack',
             'total_internal_rows':len(internal),'total_cedant_rows':len(infopack),'total_base_keys':base_count,
             'matched_exact':exact,'matched_diff':diff,'matched_unvalued':unvalued,'total_matched':matched,'not_matched':len(results)-matched,
             'match_rate_pct':round(100*len(matched_bases)/base_count,2) if base_count else 0,
             'total_variance':number(total_delta) if raw_complete and len(raw_currencies)<=1 else None,
             'total_variance_idr':number(total_idr) if idr_complete else None,
             'total_master_outstanding':total(counted_i),'total_cedant_outstanding':total(counted_e),
             'total_master_outstanding_idr':total(counted_i,True),'total_cedant_outstanding_idr':total(counted_e,True),
             'only_in_internal':sum(key(r) is None or key(r) not in ee for r in internal),
             'only_in_cedant':sum(key(r) is None or key(r) not in ii for r in infopack),
             'calculation_statuses':dict(statuses),'match_fields':fields,'aggregate_internal':False,'preview_limit':limit,
             'truncated':limit is not None and len(results)>limit,
             'matched_totals':{'internal_idr':total(matched_counted_i,True),'cedant_idr':total(matched_counted_e,True),'variance_idr':number(matched_delta_idr) if matched_idr_complete else None,'internal_rows':len(matched_counted_i),'cedant_rows':len(matched_counted_e)}}
    return {'summary':summary,'base_columns':result_columns(pov),'total_rows':len(results),
            'rows':results[:limit] if limit is not None else results,'all_rows':results if limit is None else None}

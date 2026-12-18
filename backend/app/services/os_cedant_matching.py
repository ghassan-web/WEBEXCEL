"""Read-only OS Cedant reconciliation on standardized fields, independent of SAS/DB."""
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import re

FIELDS = {'loss_ref':'Loss Ref', 'class_code':'COB', 'dol':'Date of Loss (DOL)', 'insured':'Insured', 'currency':'Currency', 'cedant_name':'Cedant'}
INTERNAL_COLUMNS = {'cedant_code':('cedant','cedant_code'), 'loss_ref':('loss_ref',), 'class_code':('class','class_code','cob'), 'dol':('loss_date','dol'), 'insured':('insured',), 'currency':('currency',), 'outstanding':('net',), 'net':('net',), 'ourloss':('ourloss',), 'os_doc':('os_doc',), 'os_rate':('os_rate',), 'broker':('broker',), 'year':('os_year',), 'month':('os_month',)}

def result_columns(pov):
    sides = ('internal','cedant') if pov == 'internal_vs_cedant' else ('cedant','internal')
    fields = ('cedant_name','loss_ref','cob','dol','insured','currency','outstanding','periode')
    return ['match_id','table_name',*[f'{f}_{side}' for side in sides for f in fields],
            'broker_internal','keterangan_loss_ref','keterangan_os','os_rate',
            *[f'outstanding_{side}_idr' for side in sides],
            'flag_match','match_at','flag_hitung','selisih','selisih_idr']


def normalized(value):
    if value is None:return ''
    if isinstance(value,(date,datetime)):return value.strftime('%Y-%m-%d')
    s=re.sub(r'\s+',' ',str(value).strip()).casefold()
    return '' if s in {'','null','none','nan','nat','-'} else s

def money(value):
    if value is None or str(value).strip()=='':return None
    try:
        # SQL numeric values retain full precision; text uses the upload's canonical numeric format.
        d=Decimal(str(value).strip().replace(',',''))
        return d if d.is_finite() else None
    except InvalidOperation:return None

def date_key(value):
    if isinstance(value,(date,datetime)):return value.strftime('%Y-%m-%d')
    s=str(value or '').strip()
    try:return datetime.fromisoformat(s.replace('Z','+00:00')).date().isoformat()
    except ValueError:pass
    months={'januari':'January','februari':'February','maret':'March','april':'April','mei':'May','juni':'June','juli':'July','agustus':'August','september':'September','oktober':'October','november':'November','desember':'December'}
    for source,target in months.items():s=re.sub(r'\b'+source+r'\b',target,s,flags=re.I)
    for pattern in ('%d/%m/%Y','%d-%m-%Y','%d %B %Y','%d %b %Y','%d-%b-%Y'):
        try:return datetime.strptime(s,pattern).date().isoformat()
        except ValueError:pass
    return ''

def period(row):
    try:
        y,m=int(row.get('year')),int(row.get('month'))
        return (y,m) if 1900<=y<=9999 and 1<=m<=12 else None
    except (TypeError,ValueError):return None

def reconcile(internal, external, fields, pov, *, class_aliases=None, limit=1000, max_pairs=250000):
    """Every base record remains visible; blank keys never match; each source amount counts once."""
    if pov not in {'internal_vs_cedant','cedant_vs_internal'}:raise ValueError('POV OS Cedant tidak dikenal.')
    if not fields or len(set(fields))!=len(fields) or any(f not in FIELDS for f in fields):raise ValueError('Pilih field pencocokan yang valid tanpa duplikasi.')
    aliases=class_aliases or {}
    def key(r):
        p=period(r)
        if p is None:return None
        values=[]
        for f in fields:
            v=date_key(r.get(f)) if f=='dol' else normalized(r.get(f))
            if f=='loss_ref' and re.sub(r'[^a-z0-9]','',v) in {'','0','none','na','nil','tba','tbc','various','total','pleaseadvise','asattached','claimno','refno','documentnumber'}:return None
            if f=='class_code':v=aliases.get(v,v)
            if not v:return None
            values.append(v)
        scope=normalized(r.get('scope_cedant_code') or r.get('cedant_code'))
        return (scope,p,*values) if scope else None
    ii=defaultdict(list);ee=defaultdict(list)
    for n,r in enumerate(internal):
        k=key(r)
        if k is not None:ii[k].append(n)
    for n,r in enumerate(external):
        k=key(r)
        if k is not None:ee[k].append(n)
    base_internal=pov=='internal_vs_cedant'
    base=internal if base_internal else external
    other=ee if base_internal else ii
    predicted=sum(max(1,len(other.get(key(r),[]))) if key(r) is not None else 1 for r in base)
    if predicted>max_pairs:raise ValueError(f'Pilihan field menghasilkan {predicted:,} pasangan. Tambahkan Loss Ref, DOL, atau field lain untuk mempersempit pencocokan.')
    rates=defaultdict(set)
    for r in internal:
        p=period(r);c=normalized(r.get('currency'));rate=money(r.get('os_rate'))
        if p and c and rate is not None and rate>0:rates[(p,c)].add(rate)
    def rate_for(r, counterpart=None):
        if not r:return None
        c=normalized(r.get('currency'))
        if c=='idr':return Decimal(1)
        if not c:return None
        options=rates.get((period(r),c),set())
        if counterpart and period(r)==period(counterpart) and c==normalized(counterpart.get('currency')):
            if r is not counterpart and len(options)>1:return None
            value=money(counterpart.get('os_rate'))
            if value is not None and value>0:return value
        return next(iter(options)) if len(options)==1 else None
    def convert(amount,rate):return amount*rate if amount is not None and rate is not None else None
    def numeric(value):return float(value) if value is not None else None
    def display(r,f):return r.get(f) if r else None
    seen_i=set();seen_e=set();matched_i=set();matched_e=set();results=[];timestamp=datetime.now(timezone.utc).isoformat()
    exact=diff=unmatched=matched=unvalued=0
    total_delta=Decimal(0);total_delta_idr=Decimal(0);raw_complete=idr_complete=True
    matched_delta_idr=Decimal(0);matched_idr_complete=True
    raw_currencies=set();matched_base=set()
    for b,record in enumerate(base):
        k=key(record);partners=other.get(k,[]) if k is not None else []
        for o in partners or [None]:
            i=b if base_internal else o;e=o if base_internal else b
            ir=internal[i] if i is not None else None;er=external[e] if e is not None else None
            fi=int(i is not None and i not in seen_i);fe=int(e is not None and e not in seen_e)
            flag=fi if base_internal else fe
            if i is not None:seen_i.add(i)
            if e is not None:seen_e.add(e)
            ia=money(display(ir,'outstanding')) if ir else Decimal(0)
            ea=money(display(er,'outstanding')) if er else Decimal(0)
            ic=normalized(display(ir,'currency'));ec=normalized(display(er,'currency'))
            comparable=bool((not ir or ic) and (not er or ec) and (not ir or not er or ic==ec))
            ri=rate_for(ir,ir);rext=rate_for(er,ir)
            iid=convert(ia,ri) if ir else Decimal(0);eid=convert(ea,rext) if er else Decimal(0)
            effective_i=ia*fi if ia is not None else (Decimal(0) if not fi else None)
            effective_e=ea*fe if ea is not None else (Decimal(0) if not fe else None)
            effective_i_idr=iid*fi if iid is not None else (Decimal(0) if not fi else None)
            effective_e_idr=eid*fe if eid is not None else (Decimal(0) if not fe else None)
            sign=1 if base_internal else -1
            delta=sign*(effective_i-effective_e) if comparable and effective_i is not None and effective_e is not None else None
            delta_idr=sign*(effective_i_idr-effective_e_idr) if effective_i_idr is not None and effective_e_idr is not None else None
            if delta is None:raw_complete=False
            else:total_delta+=delta
            if delta_idr is None:idr_complete=False
            else:total_delta_idr+=delta_idr
            raw_currencies.update(c for c in (ic,ec) if c)
            ismatch=ir is not None and er is not None
            if ismatch:
                matched_i.add(i);matched_e.add(e)
                if delta_idr is None:matched_idr_complete=False
                else:matched_delta_idr+=delta_idr
                matched+=1;matched_base.add(b)
                if comparable and ia is not None and ea is not None:
                    if ia==ea:exact+=1;status='matched_exact'
                    else:diff+=1;status='matched_diff'
                else:unvalued+=1;status='matched_unvalued'
            else:unmatched+=1;status='only_in_internal' if ir else 'only_in_cedant'
            view={'match_id':len(results)+1,'table_name':str(display(er,'table_name') or record.get('table_name') or '').removeprefix('webos_claim_cedant_')}
            for suffix,row in ([('internal',ir),('cedant',er)] if base_internal else [('cedant',er),('internal',ir)]):
                for f in ('cedant_name','loss_ref','class_code','dol','insured','currency','outstanding'):
                    name='cob' if f=='class_code' else f
                    value=display(row,f)
                    if f=='dol':value=date_key(value) or None
                    if f=='outstanding':value=numeric(money(value))
                    view[f'{name}_{suffix}']=value
                p=period(row) if row else None
                view[f'periode_{suffix}']=f'{p[1]:02d} {p[0]}' if p else None
            view.update(broker_internal=display(ir,'broker'),keterangan_loss_ref=display(er,'keterangan_loss_ref'),keterangan_os=display(er,'keterangan_os'),os_rate=numeric(ri or rext),outstanding_internal_idr=numeric(iid) if ir else None,outstanding_cedant_idr=numeric(eid) if er else None,flag_match='MATCHING' if ismatch else 'NOT MATCHING',flag_hitung=flag,match_at=timestamp,selisih=numeric(delta),selisih_idr=numeric(delta_idr))
            missing=[]
            if k is None:missing.append('Kunci pencocokan kosong/tidak valid atau periode belum tersedia')
            if not comparable:missing.append('Currency berbeda atau belum tersedia; selisih asli tidak dihitung')
            if delta_idr is None:missing.append('Nominal atau kurs sesuai currency/periode belum tersedia atau ambigu')
            view['catatan']='; '.join(missing) or None
            results.append({'match_key':' | '.join(str(display(record,f) or '') for f in fields),'ketersediaan':'ADA' if ismatch else 'TIDAK ADA','flag_match':view['flag_match'],'match_status':status,'diff_type':'changed' if status=='matched_diff' else ('matched' if ismatch else ('only_in_a' if ir else 'only_in_b')),'master_outstanding':numeric(ia) if ir else None,'cedant_outstanding':numeric(ea) if er else None,'variance':numeric(delta),'internal_row_count':len(ii.get(k,[])) if k else int(bool(ir)),'cedant_row_count':len(ee.get(k,[])) if k else int(bool(er)),'base_row':view,'compare_row':None})
    def total(rows,indices,idr=False):
        amounts=[];currencies=set()
        for n in indices:
            r=rows[n];a=money(r.get('outstanding'));currencies.add(normalized(r.get('currency')))
            if idr:a=convert(a,rate_for(r,r if rows is internal else None))
            if a is None:return None
            amounts.append(a)
        return numeric(sum(amounts,Decimal(0))) if idr or (len(currencies)<=1 and '' not in currencies) else None
    summary={'pov':pov,'pov_label':'Internal → OS Cedant' if base_internal else 'OS Cedant → Internal','dataset_type':'OS Cedant','total_internal_rows':len(internal),'total_cedant_rows':len(external),'total_base_keys':len(base),'matched_exact':exact,'matched_diff':diff,'matched_unvalued':unvalued,'total_matched':matched,'not_matched':unmatched,'match_rate_pct':round(100*len(matched_base)/len(base),2) if base else 0,'total_variance':numeric(total_delta) if raw_complete and len(raw_currencies)<=1 else None,'total_variance_idr':numeric(total_delta_idr) if idr_complete else None,'total_master_outstanding':total(internal,seen_i),'total_cedant_outstanding':total(external,seen_e),'total_master_outstanding_idr':total(internal,seen_i,True),'total_cedant_outstanding_idr':total(external,seen_e,True),'only_in_internal':sum(key(r) is None or key(r) not in ee for r in internal),'only_in_cedant':sum(key(r) is None or key(r) not in ii for r in external),'match_fields':fields,'aggregate_internal':False,'preview_limit':limit,'truncated':limit is not None and len(results)>limit}
    summary['matched_totals'] = {'internal_idr':total(internal,matched_i,True),'cedant_idr':total(external,matched_e,True),'variance_idr':numeric(matched_delta_idr) if matched_idr_complete else None,'internal_rows':len(matched_i),'cedant_rows':len(matched_e)}
    return {'summary':summary,'base_columns':result_columns(pov),'total_rows':len(results),'rows':results[:limit] if limit is not None else results,'all_rows':results if limit is None else None}

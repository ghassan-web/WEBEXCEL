"""SELECT-only adapter for fsi_db.clickhouse OSCLN/treaty and cedant InfoPack results."""
import os
import re
from fastapi import HTTPException
from sqlalchemy import text
from .os_cedant_matching import FIELDS, INTERNAL_COLUMNS, normalized, period
from .infopack_matching import reconcile_infopack


def configuration():
    settings={
        'schema':os.getenv('FSI_TREATY_SCHEMA','clickhouse').strip() or 'clickhouse',
        'table':os.getenv('FSI_TREATY_TABLE','treaty').strip() or 'treaty',
        'code':os.getenv('FSI_TREATY_CODE_COLUMN','trt_code').strip() or 'trt_code',
        'share':os.getenv('FSI_TREATY_SHARE_COLUMN','trt_snd_shr').strip() or 'trt_snd_shr',
        'kind':os.getenv('FSI_TREATY_KIND_COLUMN','').strip(),
        'outstanding':os.getenv('FSI_INFOPACK_OUTSTANDING_COLUMN','ourloss').strip() or 'ourloss',
    }
    for name,value in settings.items():
        if value and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_$]*',value):
            raise HTTPException(status_code=422,detail=f'Konfigurasi InfoPack {name} bukan identifier yang valid.')
    return settings


def infopack_plan(db, table_name, *, result_schema, webos_table, list_columns):
    # Existing Master Data resolver anchors fields to physical successful-upload columns.
    from ..routers.master import _master_result_field_map
    from .cedant_result_schema import infopack_result_table_name
    if not table_name.startswith('webos_claim_infopack_'):
        raise HTTPException(status_code=422,detail='Pilih tabel hasil InfoPack untuk POV ini.')
    if not db.execute(text('SELECT table_name FROM information_schema.tables WHERE table_schema=:schema AND table_name=:table AND table_type=\'BASE TABLE\''),{'schema':result_schema,'table':table_name}).scalar():
        raise HTTPException(status_code=404,detail='Tabel InfoPack tidak ditemukan.')
    prep=db.get_bind().dialect.identifier_preparer
    quoted=f'{prep.quote_schema(result_schema)}.{prep.quote(table_name)}'
    codes=db.execute(text(f'SELECT DISTINCT cedant_code FROM {quoted} WHERE cedant_code IS NOT NULL LIMIT 2')).scalars().all()
    if len(codes)!=1: raise HTTPException(status_code=422,detail='Tabel InfoPack harus berisi tepat satu cedant.')
    code=str(codes[0])
    company=db.execute(text(f'SELECT cedant_code,cedant_name,cedant_short_name FROM {webos_table("oscedant_code")} WHERE cedant_code=:code'),{'code':code}).mappings().first()
    if not company or infopack_result_table_name(company['cedant_short_name'])!=table_name:
        raise HTTPException(status_code=422,detail='Identitas tabel InfoPack tidak sesuai master cedant.')
    cols={r['name'] for r in list_columns(db,result_schema,table_name)}
    external=_master_result_field_map(db,cedant_code=code,is_infopack=True)
    external={f:c for f,c in external.items() if c in cols}
    external.update(year='reporting_year' if 'reporting_year' in cols else None,month='reporting_month' if 'reporting_month' in cols else None)
    if not {'id','cedant_code'}<=cols: raise HTTPException(status_code=422,detail='ID sumber InfoPack tidak tersedia.')
    return {'table_name':table_name,'quoted':quoted,'company':dict(company),'external':external,'columns':cols}


def internal_plan(columns, settings):
    lookup={c['name'].casefold():c['name'] for c in columns}
    result={f:next((lookup[a] for a in names if a in lookup),None) for f,names in INTERNAL_COLUMNS.items()}
    result['outstanding']=lookup.get(settings['outstanding'].casefold())
    result['refcode']=lookup.get('refcode') or lookup.get('ref_code')
    return result


def treaty_plan(fsi_db, list_columns, settings):
    lookup={c['name'].casefold():c['name'] for c in list_columns(fsi_db,settings['schema'],settings['table'])}
    code=lookup.get(settings['code'].casefold());share=lookup.get(settings['share'].casefold())
    if not code or not share:
        raise HTTPException(status_code=422,detail=f"Tabel {settings['schema']}.{settings['table']} atau kolom {settings['code']}/{settings['share']} belum tersedia. Periksa konfigurasi treaty.")
    if settings['kind']:
        kind=[lookup[settings['kind'].casefold()]] if settings['kind'].casefold() in lookup else []
        if not kind: raise HTTPException(status_code=422,detail='FSI_TREATY_KIND_COLUMN tidak ditemukan pada tabel treaty.')
    else:
        kind=[lookup[c] for c in ('trt_name','trt_sname','trt_lname','trt_desc','trt_description','trt_long_name','trt_short_name','trt_sdesc','trt_type','trt_subtype') if c in lookup]
    prep=fsi_db.get_bind().dialect.identifier_preparer
    return {'code':code,'share':share,'kind':kind,'quoted':f"{prep.quote_schema(settings['schema'])}.{prep.quote(settings['table'])}"}


def fields_response(db,fsi_db,table_name,*,result_schema,webos_table,list_columns,fsi_schema,fsi_table):
    settings=configuration();plan=infopack_plan(db,table_name,result_schema=result_schema,webos_table=webos_table,list_columns=list_columns)
    internal=internal_plan(list_columns(fsi_db,fsi_schema,fsi_table),settings)
    treaty=treaty_plan(fsi_db,list_columns,settings)
    fields=[{'value':f,'label':label,'required':f=='loss_ref','available':bool(f=='cedant_name' or (plan['external'].get(f) and internal.get(f))),
             'internal_column':internal.get(f),'cedant_column':plan['external'].get(f)} for f,label in FIELDS.items()]
    ready=bool(plan['external'].get('loss_ref') and internal.get('loss_ref') and internal.get('refcode') and internal.get('outstanding') and (plan['external'].get('surplus_outstanding') or plan['external'].get('qs_outstanding')))
    return {'fields':fields,'cedant_name':plan['company']['cedant_name'],'outstanding_available':ready,
            'internal_amount_column':settings['outstanding'],'treaty_source':f"{settings['schema']}.{settings['table']}",
            'treaty_kind_columns':treaty['kind'],'treaty_share_unit':'percent_points'}


def run_infopack_preview(db,fsi_db,payload,*,result_schema,webos_table,list_columns,fsi_schema,fsi_table,limit):
    fields=payload.get('match_fields')
    if not isinstance(fields,list) or 'loss_ref' not in fields or len(fields)!=len(set(fields)) or any(f not in FIELDS for f in fields):
        raise HTTPException(status_code=422,detail='Loss Ref wajib untuk matching InfoPack. Field tambahan harus valid dan tidak berulang.')
    settings=configuration()
    plan=infopack_plan(db,payload['result_table'],result_schema=result_schema,webos_table=webos_table,list_columns=list_columns)
    fsi_cols=list_columns(fsi_db,fsi_schema,fsi_table)
    internal=internal_plan(fsi_cols,settings);treaty=treaty_plan(fsi_db,list_columns,settings)
    for field in ('loss_ref','refcode','outstanding','year','month'):
        if not internal.get(field): raise HTTPException(status_code=422,detail=f'Kolom OSCLN untuk {field} belum tersedia; pembanding nominal: {settings["outstanding"]}.')
    for field in fields:
        if field!='cedant_name' and (not plan['external'].get(field) or not internal.get(field)):
            raise HTTPException(status_code=422,detail=f'Mapping {FIELDS[field]} belum tersedia di kedua sisi.')
    if not plan['external'].get('year') or not plan['external'].get('month'):
        raise HTTPException(status_code=422,detail='Periode InfoPack belum tersedia.')
    company=plan['company'];code=str(company['cedant_code']);where=['cedant_code=:code'];params={'code':code}
    for field,arg in [('month','reporting_month'),('year','reporting_year')]:
        if payload.get(arg) not in (None,''):
            try: value=int(payload[arg])
            except (ValueError,TypeError): raise HTTPException(status_code=422,detail='Periode tidak valid.')
            if not (1<=value<=12 if field=='month' else 1900<=value<=9999): raise HTTPException(status_code=422,detail='Periode tidak valid.')
            where.append(f'{arg}=:{arg}');params[arg]=value
    file_type=payload.get('infopack_type') or 'PROPORTIONAL'
    if file_type not in {'PROPORTIONAL','NON-PROPORTIONAL'}: raise HTTPException(status_code=422,detail='Pilih tipe InfoPack yang valid.')
    if 'treaty_type' in plan['columns']:
        where.append('treaty_type=:file_type');params['file_type']=file_type
    elif file_type!='PROPORTIONAL':
        raise HTTPException(status_code=422,detail='Tabel lama belum memiliki tipe InfoPack. Unggah ulang dengan tipe yang benar.')
    raw=db.execute(text(f'SELECT * FROM {plan["quoted"]} WHERE '+ ' AND '.join(where)+' ORDER BY id'),params).mappings().all()
    def standard(row,columns): return {f:row.get(c) for f,c in columns.items() if c}
    external=[]
    for row in raw:
        item=standard(row,plan['external']);item.update(source_id=row['id'],cedant_code=code,cedant_name=company['cedant_name'],table_name=plan['table_name'],
            keterangan_loss_ref=plan['external'].get('loss_ref'),surplus_outstanding_header=plan['external'].get('surplus_outstanding'),qs_outstanding_header=plan['external'].get('qs_outstanding'))
        external.append(item)
    periods=sorted({period(r) for r in external if period(r)})
    if len(periods)>240: raise HTTPException(status_code=422,detail='Pilih periode untuk membatasi pembacaan internal.')
    if not periods: return reconcile_infopack([],external,[],fields,payload['pov'],limit=limit)
    prep=fsi_db.get_bind().dialect.identifier_preparer;q=prep.quote
    source=f'{prep.quote_schema(fsi_schema)}.{q(fsi_table)}'
    conditions=[];bind={}
    lookup={r['name'].casefold():r['name'] for r in fsi_cols}
    for n,(year,month) in enumerate(periods):
        clause=f'CAST({q(internal["year"])} AS INTEGER)=:y{n} AND CAST({q(internal["month"])} AS INTEGER)=:m{n}'
        bind.update({f'y{n}':year,f'm{n}':month})
        if 'tty5' in lookup:
            clause+=f" AND LPAD(regexp_replace(CAST({q(lookup['tty5'])} AS TEXT),'[^0-9]','','g'),6,'0')=:tty{n}"
            bind[f'tty{n}']=f'{month:02d}{year}'
        conditions.append('('+clause+')')
    master=[dict(r) for r in db.execute(text(f'SELECT cedant_code,cedant_name,cedant_short_name FROM {webos_table("oscedant_code")}')).mappings()]
    identity={normalized(code),normalized(company['cedant_name']),normalized(company.get('cedant_short_name'))}-{''}
    for row in master:
        if normalized(row.get('cedant_name'))==normalized(company['cedant_name']) or (normalized(row.get('cedant_short_name')) and normalized(row.get('cedant_short_name'))==normalized(company.get('cedant_short_name'))):
            identity.add(normalized(row['cedant_code']))
    scopecols=[lookup[c] for c in ('cedant','cedant_code','broker','broker_code') if c in lookup]
    if not scopecols: raise HTTPException(status_code=422,detail='Kolom identitas internal tidak tersedia. Pembacaan lintas cedant diblokir.')
    binds=[]
    for c in scopecols:
        for n,value in enumerate(sorted(identity)):
            binds.append(f'LOWER(BTRIM(CAST({q(c)} AS TEXT)))=:identity{n}');bind[f'identity{n}']=value
    clauses=['('+' OR '.join(conditions)+')','('+' OR '.join(binds)+')']
    if payload.get('cedant_filter'):
        value=str(payload['cedant_filter']).strip().casefold();bind['extra_filter']='%'+value+'%'
        clauses.append('('+' OR '.join(f'LOWER(CAST({q(c)} AS TEXT)) LIKE :extra_filter' for c in scopecols)+')')
    internal_raw=fsi_db.execute(text(f'SELECT * FROM {source} WHERE '+' AND '.join(clauses)),bind).mappings().all()
    names={normalized(r['cedant_code']):r['cedant_name'] for r in master};internal_rows=[]
    for n,row in enumerate(internal_raw):
        item=standard(row,internal);actual=item.get('cedant_code') or code
        item.update(source_id=n,scope_cedant_code=code,cedant_code=actual,cedant_name=names.get(normalized(actual),actual),table_name=plan['table_name'])
        if item.get('broker'): item['broker']=names.get(normalized(item['broker']),item['broker'])
        internal_rows.append(item)
    refs=sorted({normalized(r.get('refcode')) for r in internal_rows}-{''});treaties=[]
    for start in range(0,len(refs),1000):
        rows=fsi_db.execute(text(f'SELECT * FROM {treaty["quoted"]} WHERE LOWER(BTRIM(CAST({q(treaty["code"])} AS TEXT)))=ANY(CAST(:codes AS TEXT[]))'),{'codes':refs[start:start+1000]}).mappings()
        for row in rows:
            treaties.append({'code':row.get(treaty['code']),'share':row.get(treaty['share']),
                             'kind':' '.join(str(row.get(c) or '') for c in treaty['kind'])})
    alias_candidates={}
    for row in db.execute(text(f'SELECT class_code,class_name FROM {webos_table("master_class_code")}')).mappings():
        for value in (row['class_code'],row['class_name']):
            if normalized(value): alias_candidates.setdefault(normalized(value),set()).add(normalized(row['class_code']))
    aliases={k:next(iter(v)) for k,v in alias_candidates.items() if len(v)==1}
    try: result=reconcile_infopack(internal_rows,external,treaties,fields,payload['pov'],class_aliases=aliases,limit=limit)
    except ValueError as exc: raise HTTPException(status_code=422,detail=str(exc)) from exc
    result['summary'].update(result_table=plan['table_name'],master_outstanding_col=settings['outstanding'],
        cedant_outstanding_col='Surplus/QS × treaty share RIU',treaty_source=f"{settings['schema']}.{settings['table']}",
        treaty_kind_columns=treaty['kind'],infopack_type=file_type,treaty_share_unit='percent_points')
    return result

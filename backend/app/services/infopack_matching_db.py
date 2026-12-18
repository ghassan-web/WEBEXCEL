"""SELECT-only adapter for fsi_db.clickhouse OSCLN/treaty and cedant InfoPack results."""
import os
import re
from fastapi import HTTPException
from .sql_identifiers import text_identifier_preparer
from sqlalchemy import text
from .os_cedant_matching import FIELDS, INTERNAL_COLUMNS, normalized, period
from .infopack_matching import reconcile_infopack, validate_match_fields
from .outstanding_basis import add_trial_filter, reconcile_bases, require_basis_columns, selected_basis


def configuration():
    settings={
        'schema':os.getenv('FSI_TREATY_SCHEMA','clickhouse').strip() or 'clickhouse',
        'table':os.getenv('FSI_TREATY_TABLE','treaty').strip() or 'treaty',
        'code':os.getenv('FSI_TREATY_CODE_COLUMN','trt_code').strip() or 'trt_code',
        'share':os.getenv('FSI_TREATY_SHARE_COLUMN','trt_snd_shr').strip() or 'trt_snd_shr',
    }
    for name,value in settings.items():
        if value and not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_$]*',value):
            raise HTTPException(status_code=422,detail=f'Konfigurasi InfoPack {name} bukan identifier yang valid.')
    return settings


INSURED_COLUMN_ALIASES = (
    'insured', 'insured_name', 'name_of_insured', 'name_ttg', 'nama_ttg',
    'tertanggung', 'nama_tertanggung', 'assured', 'assured_name',
)


def resolve_insured_column(columns, mapped_headers=(), *, aliases=INSURED_COLUMN_ALIASES):
    """Prefer mapped headers and return the exact physical identifier."""
    columns = tuple(columns)
    by_name = {column.strip().casefold(): column for column in columns}

    def header_key(value):
        return re.sub(r'[^a-z0-9]+', '', str(value).casefold())

    by_key = {}
    for column in columns:
        by_key.setdefault(header_key(column), []).append(column)
    for header in (*mapped_headers, *aliases):
        if not header:
            continue
        exact = by_name.get(str(header).strip().casefold())
        if exact:
            return exact
        matches = by_key.get(header_key(header), ())
        if len(matches) == 1:
            return matches[0]
    return None


def resolve_infopack_insured_column(columns, mapped_headers):
    return resolve_insured_column(
        columns, mapped_headers,
        aliases=(*INSURED_COLUMN_ALIASES, 'Policy No. / Insured'),
    )


def mapped_infopack_insured_headers(db, cedant_code, webos_table):
    return db.execute(
        text(
            "SELECT m.header_name "
            f"FROM {webos_table('mapping_infopack')} m "
            f"JOIN {webos_table('master_field')} f ON f.field_id = m.field_id "
            "WHERE m.cedant_code = :cedant_code "
            "AND UPPER(BTRIM(f.dataset_type)) = 'INFOPACK' "
            "AND LOWER(BTRIM(f.field_name)) IN ('insured', 'title') "
            "AND m.source_type = 'column' AND m.header_name IS NOT NULL "
            "ORDER BY m.is_active DESC NULLS LAST, m.mapping_version DESC, m.mapping_id DESC"
        ),
        {"cedant_code": cedant_code},
    ).scalars().all()


def infopack_plan(db, table_name, *, result_schema, webos_table, list_columns):
    # Existing Master Data resolver anchors fields to physical successful-upload columns.
    from ..routers.master import _master_result_field_map
    from .cedant_result_schema import infopack_result_table_name
    if not table_name.startswith('webos_claim_infopack_'):
        raise HTTPException(status_code=422,detail='Pilih tabel hasil InfoPack untuk POV ini.')
    if not db.execute(text('SELECT table_name FROM information_schema.tables WHERE table_schema=:schema AND table_name=:table AND table_type=\'BASE TABLE\''),{'schema':result_schema,'table':table_name}).scalar():
        raise HTTPException(status_code=404,detail='Tabel InfoPack tidak ditemukan.')
    prep=text_identifier_preparer(db)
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
    if not external.get('insured'):
        mapped_headers = mapped_infopack_insured_headers(db, code, webos_table)
        insured_column = resolve_infopack_insured_column(cols, mapped_headers)
        if insured_column:
            external['insured'] = insured_column
    external.update(year='reporting_year' if 'reporting_year' in cols else None,month='reporting_month' if 'reporting_month' in cols else None)
    if not {'id','cedant_code'}<=cols: raise HTTPException(status_code=422,detail='ID sumber InfoPack tidak tersedia.')
    return {'table_name':table_name,'quoted':quoted,'company':dict(company),'external':external,'columns':cols}


def internal_plan(columns):
    lookup={c['name'].casefold():c['name'] for c in columns}
    result={f:next((lookup[a] for a in names if a in lookup),None) for f,names in INTERNAL_COLUMNS.items()}
    result.pop('outstanding', None)
    if not result['insured']:
        result['insured'] = resolve_insured_column(lookup.values())
    result['refcode']=lookup.get('refcode') or lookup.get('ref_code')
    return result


def treaty_plan(fsi_db, list_columns, settings):
    lookup={c['name'].casefold():c['name'] for c in list_columns(fsi_db,settings['schema'],settings['table'])}
    code=lookup.get(settings['code'].casefold());share=lookup.get(settings['share'].casefold())
    if not code or not share:
        raise HTTPException(status_code=422,detail=f"Tabel {settings['schema']}.{settings['table']} atau kolom {settings['code']}/{settings['share']} belum tersedia. Periksa konfigurasi treaty.")
    kind=[lookup[c] for c in ('trt_name','trt_sname','trt_lname','trt_desc','trt_description','trt_long_name','trt_short_name','trt_sdesc','trt_type','trt_subtype') if c in lookup]
    prep=text_identifier_preparer(fsi_db)
    return {'code':code,'share':share,'kind':kind,'quoted':f"{prep.quote_schema(settings['schema'])}.{prep.quote(settings['table'])}"}


def fields_response(db,fsi_db,table_name,*,result_schema,webos_table,list_columns,fsi_schema,fsi_table):
    settings=configuration();plan=infopack_plan(db,table_name,result_schema=result_schema,webos_table=webos_table,list_columns=list_columns)
    internal=internal_plan(list_columns(fsi_db,fsi_schema,fsi_table))
    treaty=treaty_plan(fsi_db,list_columns,settings)
    fields=[{'value':f,'label':label,'required':False,'available':bool(f=='cedant_name' or (plan['external'].get(f) and internal.get(f))),
             'internal_column':internal.get(f),'cedant_column':plan['external'].get(f)} for f,label in FIELDS.items()]
    ready=bool(internal.get('refcode') and (internal.get('net') or internal.get('ourloss')) and (plan['external'].get('surplus_outstanding') or plan['external'].get('qs_outstanding')))
    return {'fields':fields,'cedant_name':plan['company']['cedant_name'],'outstanding_available':ready,
            'available_internal_bases':[key for key in ('net', 'ourloss') if internal.get(key)],'treaty_source':f"{settings['schema']}.{settings['table']}",
            'treaty_kind_columns':treaty['kind'],'treaty_share_unit':'percent_points'}


def run_infopack_preview(db,fsi_db,payload,*,result_schema,webos_table,list_columns,fsi_schema,fsi_table,limit):
    fields=payload.get('match_fields')
    try:
        validate_match_fields(fields)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    settings=configuration()
    plan=infopack_plan(db,payload['result_table'],result_schema=result_schema,webos_table=webos_table,list_columns=list_columns)
    fsi_cols=list_columns(fsi_db,fsi_schema,fsi_table)
    internal=internal_plan(fsi_cols);treaty=treaty_plan(fsi_db,list_columns,settings)
    basis = selected_basis(payload, 'both')
    require_basis_columns(basis, internal)
    for field in ('refcode', 'year', 'month'):
        if not internal.get(field):
            raise HTTPException(status_code=422, detail=f'Kolom OSCLN untuk {field} belum tersedia.')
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
    if not periods:
        def empty(rows):
            return reconcile_infopack(rows, external, [], fields, payload['pov'], limit=limit)
        return reconcile_bases([], basis, empty)
    prep=text_identifier_preparer(fsi_db);q=prep.quote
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
    add_trial_filter(clauses, bind, periods, internal, q)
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
    def compare(rows):
        return reconcile_infopack(rows, external, treaties, fields, payload['pov'], class_aliases=aliases, limit=limit)
    try:
        result = reconcile_bases(internal_rows, basis, compare)
    except ValueError as exc: raise HTTPException(status_code=422,detail=str(exc)) from exc
    result['summary'].update(result_table=plan['table_name'],cedant_code=code,cedant_name=name,
        scope_periods=[{'year':y,'month':m} for y,m in periods],master_outstanding_col=basis,
        cedant_outstanding_col='Surplus/QS × treaty share RIU',treaty_source=f"{settings['schema']}.{settings['table']}",
        treaty_kind_columns=treaty['kind'],infopack_type=file_type,treaty_share_unit='percent_points')
    return result

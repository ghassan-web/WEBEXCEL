"""Database adapters for field-based OS Cedant preview. SELECT only."""
from fastapi import HTTPException
from .sql_identifiers import text_identifier_preparer
from sqlalchemy import text
from .os_cedant_matching import FIELDS, INTERNAL_COLUMNS, normalized, period, reconcile
from .outstanding_basis import add_trial_filter, reconcile_bases, require_basis_columns, selected_basis
from .cedant_result_schema import resolve_result_columns, result_table_name


def field_plan(db, fsi_db, table_name, *, result_schema, webos_table, list_columns):
    if not table_name.startswith('webos_claim_cedant_'):
        raise HTTPException(status_code=422,detail='Pilih tabel hasil OS Cedant untuk pencocokan berbasis field.')
    allowed=db.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema=:schema AND table_type='BASE TABLE' AND table_name=:table"),{'schema':result_schema,'table':table_name}).scalar()
    if not allowed:raise HTTPException(status_code=404,detail='Tabel OS Cedant tidak ditemukan.')
    prep=text_identifier_preparer(db)
    quoted=f'{prep.quote_schema(result_schema)}.{prep.quote(table_name)}'
    codes=db.execute(text(f'SELECT DISTINCT cedant_code FROM {quoted} WHERE cedant_code IS NOT NULL LIMIT 2')).scalars().all()
    if len(codes)!=1:raise HTTPException(status_code=422,detail='Tabel hasil harus berisi data untuk tepat satu cedant sebelum dibandingkan.')
    code=str(codes[0])
    company=db.execute(text(f"SELECT cedant_code, cedant_name, cedant_short_name FROM {webos_table('oscedant_code')} WHERE cedant_code=:code"),{'code':code}).mappings().first()
    if not company or result_table_name(str(company['cedant_short_name']))!=table_name:
        raise HTTPException(status_code=422,detail='Identitas tabel tidak sesuai master cedant.')
    catalog=[dict(r) for r in db.execute(text(f"SELECT field_id,field_name,data_type,default_source FROM {webos_table('master_field')} WHERE UPPER(BTRIM(dataset_type))='OS CEDANT'")).mappings()]
    canonical=lambda f:{'doc_no':'loss_ref','title':'insured','cob':'class_code'}.get(f,f)
    for f in catalog:f['field_name']=canonical(f['field_name'])
    history=db.execute(text(f"SELECT f.field_name,m.header_name FROM {webos_table('mapping_cedant')} m JOIN {webos_table('master_field')} f ON f.field_id=m.field_id WHERE m.cedant_code=:code AND UPPER(BTRIM(f.dataset_type))='OS CEDANT' AND m.source_type='column' AND m.header_name IS NOT NULL ORDER BY m.mapping_version,m.mapping_id"),{'code':code}).mappings()
    first={}
    for row in history:first.setdefault(canonical(row['field_name']),row['header_name'])
    ext_columns={r['name'] for r in list_columns(db,result_schema,table_name)}
    mapping={f:h for f,h in first.items() if f in {*FIELDS,'outstanding'} and f not in {'class_code','cedant_name'}}
    resolved=resolve_result_columns(db,table_name=table_name,cedant_code=code,mapping=mapping,catalog=catalog,dataset_type='OS CEDANT') if mapping else {}
    external={f:h for f,h in resolved.items() if h in ext_columns}
    if 'class_code' in ext_columns:external['class_code']='class_code'
    for f in [*FIELDS,'outstanding']:
        # Canonical physical columns are explicit field names, not semantic guesses.
        if f not in external and f in ext_columns:external[f]=f
    external['year']='reporting_year' if 'reporting_year' in ext_columns else None
    external['month']='reporting_month' if 'reporting_month' in ext_columns else None
    return {'table_name':table_name,'quoted':quoted,'company':dict(company),'external':external}


def source_columns(columns):
    by_lower={c['name'].casefold():c['name'] for c in columns}
    return {f:next((by_lower[a] for a in aliases if a in by_lower),None) for f,aliases in INTERNAL_COLUMNS.items()}


def describe_fields(plan, internal):
    return [{'value':f,'label':label,'available':bool(f=='cedant_name' or (plan['external'].get(f) and internal.get(f))), 'internal_column':internal.get(f),'cedant_column':plan['external'].get(f)} for f,label in FIELDS.items()]


def run_preview(db,fsi_db,payload,*,plan,internal_columns,fsi_schema,fsi_table,webos_table,limit):
    fields=payload.get('match_fields')
    if not isinstance(fields,list) or not fields or len(fields)>len(FIELDS) or any(not isinstance(f,str) or f not in FIELDS for f in fields) or len(set(fields))!=len(fields):
        raise HTTPException(status_code=422,detail='Pilih minimal satu field pencocokan yang valid tanpa duplikasi.')
    for item in describe_fields(plan,internal_columns):
        if item['value'] in fields and not item['available']:raise HTTPException(status_code=422,detail=f"Mapping atau kolom {item['label']} belum tersedia pada kedua sumber.")
    basis = selected_basis(payload, 'net')
    basis_requested = 'internal_basis' in payload
    require_basis_columns(basis, internal_columns)
    if not plan['external'].get('outstanding'):
        raise HTTPException(status_code=422, detail='Mapping Outstanding cedant belum tersedia.')
    if not all(plan['external'].get(f) and internal_columns.get(f) for f in ('year','month')):
        raise HTTPException(status_code=422,detail='Kolom periode kedua sumber wajib tersedia untuk mencegah pencocokan lintas bulan.')
    where=[];params={}
    for field,key in [('month','reporting_month'),('year','reporting_year')]:
        value=payload.get(key)
        if value not in (None,''):
            try:value=int(value)
            except (TypeError,ValueError):raise HTTPException(status_code=422,detail='Periode tidak valid.')
            if (field=='month' and not 1<=value<=12) or (field=='year' and not 1900<=value<=9999):raise HTTPException(status_code=422,detail='Periode tidak valid.')
            where.append(f'{plan["external"][field]}=:{key}');params[key]=value
    raw=db.execute(text(f'SELECT * FROM {plan["quoted"]}'+(' WHERE '+' AND '.join(where) if where else '')+' ORDER BY id'),params).mappings().all()
    company=plan['company'];code=str(company['cedant_code']);name=company['cedant_name']
    def standard(r,columns):
        result={f:r.get(c) for f,c in columns.items() if c}
        result.update(cedant_code=code,cedant_name=name,table_name=plan['table_name'])
        return result
    external=[standard(r,plan['external']) for r in raw]
    for row in external:
        row.update(keterangan_loss_ref=plan['external'].get('loss_ref'),keterangan_os=plan['external'].get('outstanding'))
    periods=sorted({period(r) for r in external if period(r)})
    if len(periods)>240:raise HTTPException(status_code=422,detail='Pilih periode tabel cedant untuk membatasi pembacaan internal.')
    if not periods:
        def compare_empty(rows):
            return reconcile(rows, external, fields, payload['pov'], limit=limit)
        result = reconcile_bases([], basis, compare_empty) if basis_requested else compare_empty([])
        result['summary'].update(result_table=plan['table_name'],cedant_code=code,cedant_name=name,scope_periods=[])
        return result
    prep=text_identifier_preparer(fsi_db)
    # Bind every value; identifiers only come from database introspection.
    q=lambda c:prep.quote(c)
    conditions=[];internal_params={}
    for n,(y,m) in enumerate(periods):
        condition=f'CAST({q(internal_columns["year"])} AS INTEGER)=:y{n} AND CAST({q(internal_columns["month"])} AS INTEGER)=:m{n}'
        tty5=next((c for c in payload['_fsi_column_names'] if c.casefold()=='tty5'),None)
        if tty5:
            condition+=f" AND LPAD(regexp_replace(CAST({q(tty5)} AS TEXT),'[^0-9]','','g'),6,'0')=:period{n}"
            internal_params[f'period{n}']=f'{m:02d}{y}'
        conditions.append('('+condition+')');internal_params.update({f'y{n}':y,f'm{n}':m})
    schema_columns=payload['_fsi_column_names']
    scoped=[c for c in schema_columns if c.casefold() in {'cedant','cedant_code','broker','broker_code'}]
    if not scoped:raise HTTPException(status_code=422,detail='Kolom identitas cedant/broker internal tidak tersedia; pencocokan lintas cedant diblokir.')
    identities=[normalized(code),normalized(name),normalized(company.get('cedant_short_name'))]
    identity_conditions=[]
    for c in scoped:
        for n,v in enumerate(identities):
            if v:identity_conditions.append(f'LOWER(BTRIM(CAST({q(c)} AS TEXT)))=:company{n}');internal_params[f'company{n}']=v
    wheres=['('+' OR '.join(conditions)+')','('+' OR '.join(identity_conditions)+')']
    cedant_filter=str(payload.get('cedant_filter') or '').strip()
    if cedant_filter and not any(cedant_filter.casefold() in name for name in identities if name):
        # The existing free-text filter refines the already mandatory cedant scope.
        internal_params['extra_filter']='%'+cedant_filter.casefold()+'%'
        wheres.append('('+' OR '.join(f'LOWER(CAST({q(c)} AS TEXT)) LIKE :extra_filter' for c in scoped)+')')
    source=f'{prep.quote_schema(fsi_schema)}.{q(fsi_table)}'
    if basis_requested:
        add_trial_filter(wheres, internal_params, periods, internal_columns, q)
    internal_raw=fsi_db.execute(text(f'SELECT * FROM {source} WHERE '+' AND '.join(wheres)),internal_params).mappings().all()
    internal=[standard(r,internal_columns) for r in internal_raw]
    names={normalized(r['cedant_code']):r['cedant_name'] for r in db.execute(text(f"SELECT cedant_code,cedant_name FROM {webos_table('oscedant_code')}")).mappings()}
    for row,source_row in zip(internal,internal_raw):
        actual=source_row.get(internal_columns.get('cedant_code')) or code
        row.update(scope_cedant_code=code,cedant_code=actual,cedant_name=names.get(normalized(actual),actual))
        broker=row.get('broker')
        if broker:row['broker']=names.get(normalized(broker),broker)
    alias_candidates={}
    for r in db.execute(text(f"SELECT class_code,class_name FROM {webos_table('master_class_code')}")).mappings():
        canonical=normalized(r['class_code'])
        if not canonical:continue
        for v in [r['class_code'],r['class_name']]:
            if normalized(v):alias_candidates.setdefault(normalized(v),set()).add(canonical)
    aliases={name:next(iter(codes)) for name,codes in alias_candidates.items() if len(codes)==1}
    def compare(rows):
        return reconcile(rows, external, fields, payload['pov'], class_aliases=aliases, limit=limit)
    try:
        result = reconcile_bases(internal, basis, compare) if basis_requested else compare(internal)
    except ValueError as exc:raise HTTPException(status_code=422,detail=str(exc)) from exc
    result['summary'].update(result_table=plan['table_name'],cedant_code=code,cedant_name=name,scope_periods=[{'year':y,'month':m} for y,m in periods],master_outstanding_col=basis if basis_requested else internal_columns['outstanding'],cedant_outstanding_col=plan['external']['outstanding'])
    return result

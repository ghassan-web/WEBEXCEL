"""Corrections to physical cedant results; original values retained in relational audit."""
import hashlib
import json
from datetime import date
from fastapi import HTTPException
from .sql_identifiers import text_identifier_preparer
from sqlalchemy import text


def value_text(value):
    return value.isoformat()[:10] if hasattr(value, 'isoformat') else str(value) if value is not None else ''


def correction_plan(db, payload, *, list_tables, columns, mapping, schema, class_table, lock=False):
    dataset = payload.get('dataset')
    field = payload.get('field')
    code = str(payload.get('cedant_code') or '').strip()
    if dataset not in {'OS CEDANT', 'INFOPACK'} or field not in {'class_code', 'dol'} or not code:
        raise HTTPException(422, 'Pilih dataset, cedant, dan field koreksi yang valid.')
    try:
        month, year = int(payload['month']), int(payload['year'])
        if not 1 <= month <= 12 or not 1900 <= year <= 9999: raise ValueError()
    except (KeyError, ValueError, TypeError):
        raise HTTPException(422, 'Bulan dan tahun wajib dipilih untuk membatasi perubahan.')
    new = str(payload.get('replacement') or '').strip()
    if field == 'dol':
        try:
            if date.fromisoformat(new).isoformat() != new: raise ValueError()
        except ValueError: raise HTTPException(422, 'DOL harus tanggal valid YYYY-MM-DD.')
    else:
        new = db.execute(text(f'SELECT BTRIM(class_code) FROM {class_table} WHERE UPPER(BTRIM(class_code))=UPPER(:code)'), {'code':new}).scalar()
        if not new: raise HTTPException(422, 'Class Code harus terdapat pada master class code.')
    tables = list_tables(db, is_infopack=dataset == 'INFOPACK', cedant=code)
    prep = text_identifier_preparer(db)
    found=[]
    row_id = payload.get('row_id')
    if row_id is not None and not isinstance(row_id, str): raise HTTPException(422,'ID baris tidak valid.')
    old = payload.get('find')
    if old is not None and not isinstance(old, str): raise HTTPException(422,'Nilai pencarian tidak valid.')
    for table, _ in tables:
        cols = columns(db, table)
        fmap = mapping(db, cedant_code=code, is_infopack=dataset == 'INFOPACK')
        col = 'class_code' if field == 'class_code' else fmap.get('dol')
        if col not in cols:
            if field in cols: col=field
            else: raise HTTPException(422, f'Kolom {field} belum tersedia di tabel hasil.')
        if not {'id','cedant_code','reporting_month','reporting_year'} <= cols.keys():
            raise HTTPException(422,'Identitas dan periode tabel hasil belum lengkap.')
        qtable=f'{prep.quote_schema(schema)}.{prep.quote(table)}'
        where='cedant_code=:code AND reporting_month=:month AND reporting_year=:year'
        params={'code':code,'month':month,'year':year}
        if row_id is not None:
            prefix, sep, number=row_id.rpartition(':')
            if not sep or prefix != table or not number.isdigit(): continue
            where+=' AND id=:id';params['id']=int(number)
        else:
            where+=f" AND COALESCE({'LEFT(CAST(' + prep.quote(col) + ' AS TEXT),10)' if field == 'dol' else 'CAST(' + prep.quote(col) + ' AS TEXT)'},'')=:old";params['old']=old or ''
        rows=db.execute(text(f'SELECT id, {prep.quote(col)} AS old_value FROM {qtable} WHERE {where} ORDER BY id'+(' FOR UPDATE' if lock else '')),params).mappings().all()
        for r in rows:
            previous=value_text(r['old_value'])
            if row_id is not None and previous != (old or ''): raise HTTPException(409,'Nilai baris sudah berubah. Muat ulang data.')
            if previous != new:
                found.append({'table':table,'quoted':qtable,'column':col,'id':r['id'],'old':previous})
    signature=[dataset,code,month,year,field,new,[(r['table'],r['id'],r['old']) for r in found]]
    token=hashlib.sha256(json.dumps(signature,ensure_ascii=False,default=str).encode()).hexdigest()
    return found, token, new


def correct(db, payload, *, actor, audit_schema, apply=False, **adapters):
    # Serialize preview/apply against another correction to the same cedant/field.
    if apply:
        db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))'), {'scope':f"master-correction:{payload.get('dataset')}:{payload.get('cedant_code')}:{payload.get('field')}"})
    rows, token, new=correction_plan(db,payload,lock=apply,**adapters)
    response={'count':len(rows),'token':token,'replacement':new,'sample':[{'row_id':f"{r['table']}:{r['id']}",'before':r['old'],'after':new} for r in rows[:10]]}
    if not apply: return response
    if payload.get('token') != token: raise HTTPException(409,'Data berubah setelah preview. Lihat perubahan lagi sebelum menyimpan.')
    if not rows: raise HTTPException(422,'Tidak ada nilai yang perlu diubah.')
    prep=text_identifier_preparer(db)
    audit=f'{prep.quote_schema(audit_schema)}.webos_data_correction'
    db.execute(text(f'''CREATE TABLE IF NOT EXISTS {audit} (
        correction_id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
        dataset_type TEXT NOT NULL, table_name TEXT NOT NULL, row_id BIGINT NOT NULL,
        field_name TEXT NOT NULL, old_value TEXT, new_value TEXT NOT NULL,
        changed_by TEXT NOT NULL, changed_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP)'''))
    for r in rows:
        db.execute(text(f'UPDATE {r["quoted"]} SET {prep.quote(r["column"])}=:new WHERE id=:id'),{'new':new,'id':r['id']})
        db.execute(text(f'INSERT INTO {audit} (dataset_type,table_name,row_id,field_name,old_value,new_value,changed_by) VALUES (:dataset,:table,:id,:field,:old,:new,:actor)'),{'dataset':payload['dataset'],'table':r['table'],'id':r['id'],'field':payload['field'],'old':r['old'],'new':new,'actor':actor})
    return response

"""Share immutable header archives for identical workbook/sheet uploads.

Raw cells stay keyed to the NEW upload table_id. Only header ownership is shared.
All operations participate in the caller's transaction; no commits or raw-data writes.
"""
from sqlalchemy import text
from ..models.database import WEBOS_SCHEMA, webos_table


def reference_available(db):
    return bool(db.execute(text("SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema=:schema AND table_name=:table AND column_name='header_source_table_id')"), {'schema':WEBOS_SCHEMA,'table':webos_table('upload_table').split('.')[-1]}).scalar())


def ensure_reference_schema(db):
    if not reference_available(db):
        db.execute(text(f"ALTER TABLE {webos_table('upload_table')} ADD COLUMN IF NOT EXISTS header_source_table_id BIGINT REFERENCES {webos_table('upload_table')}(table_id) ON DELETE RESTRICT"))


def owner_expression(db, alias='u'):
    if alias not in {'u','ut'}:raise ValueError('Unrecognized internal table alias')
    return f'COALESCE({alias}.header_source_table_id, {alias}.table_id)' if reference_available(db) else f'{alias}.table_id'


def header_owner(db, table_id):
    if not reference_available(db):return int(table_id)
    value=db.execute(text(f"SELECT COALESCE(header_source_table_id, table_id) FROM {webos_table('upload_table')} WHERE table_id=:id"),{'id':int(table_id)}).scalar()
    return int(value) if value is not None else int(table_id)


def _scope(db, table_id):
    return db.execute(text(f"SELECT u.table_id,u.sheet_name,u.sheet_index,b.file_hash,b.cedant_code,b.dataset_type FROM {webos_table('upload_table')} u JOIN {webos_table('upload_batch')} b ON b.batch_id=u.batch_id WHERE u.table_id=:id"),{'id':int(table_id)}).mappings().first()


def _lock(db, scope):
    if not scope:return
    key='header-archive:'+str(tuple(str(scope.get(f) or '') for f in ['cedant_code','dataset_type','file_hash','sheet_name','sheet_index']))
    db.execute(text('SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))'),{'key':key})


def has_dependents(db, table_id):
    if not reference_available(db):return False
    return bool(db.execute(text(f"SELECT EXISTS (SELECT 1 FROM {webos_table('upload_table')} WHERE header_source_table_id=:id)"),{'id':int(table_id)}).scalar())


def detach_header_archive(db, table_id):
    """Before replacing/deleting one upload, keep shared headers alive for others."""
    if not reference_available(db):return
    table_id=int(table_id)
    _lock(db,_scope(db,table_id))
    owner=header_owner(db,table_id)
    if owner!=table_id:
        db.execute(text(f"UPDATE {webos_table('upload_table')} SET header_source_table_id=NULL WHERE table_id=:id"),{'id':table_id})
        return
    dependents=db.execute(text(f"SELECT table_id FROM {webos_table('upload_table')} WHERE header_source_table_id=:id ORDER BY table_id FOR UPDATE"),{'id':table_id}).scalars().all()
    if not dependents:return
    new_owner=int(dependents[0])
    # Promote one existing upload, retaining header_id and catalog indexes.
    db.execute(text(f"UPDATE {webos_table('header_library')} SET table_id=:new_owner WHERE table_id=:old_owner"),{'new_owner':new_owner,'old_owner':table_id})
    db.execute(text(f"UPDATE {webos_table('upload_table')} SET header_source_table_id=:new_owner WHERE header_source_table_id=:old_owner AND table_id<>:new_owner"),{'new_owner':new_owner,'old_owner':table_id})
    db.execute(text(f"UPDATE {webos_table('upload_table')} SET header_source_table_id=NULL WHERE table_id=:id"),{'id':new_owner})


def archive_headers(db, table_id, cedant_code, dataset_type, header_rows):
    """Insert headers once; return archive owner (which can be an older upload)."""
    ensure_reference_schema(db)
    table_id=int(table_id)
    scope=_scope(db,table_id)
    _lock(db,scope)
    signature=[(int(r['source_column_index']),r['original_header']) for r in header_rows]
    if scope and scope.get('file_hash') and signature:
        candidates=db.execute(text(f"SELECT u.table_id FROM {webos_table('upload_table')} u JOIN {webos_table('upload_batch')} b ON b.batch_id=u.batch_id WHERE b.file_hash=:hash AND b.cedant_code=:cedant AND UPPER(BTRIM(b.dataset_type))=:dataset AND u.sheet_name=:sheet AND u.sheet_index=:sheet_index AND u.table_id<>:id AND u.header_source_table_id IS NULL AND EXISTS (SELECT 1 FROM {webos_table('header_library')} h WHERE h.table_id=u.table_id) ORDER BY u.table_id"),{'hash':scope['file_hash'],'cedant':cedant_code,'dataset':dataset_type.strip().upper(),'sheet':scope['sheet_name'],'sheet_index':scope['sheet_index'],'id':table_id}).scalars().all()
        for candidate in candidates:
            stored=db.execute(text(f"SELECT source_column_index,original_header FROM {webos_table('header_library')} WHERE table_id=:id ORDER BY source_column_index"),{'id':int(candidate)}).all()
            if [(int(r[0]),r[1]) for r in stored]==signature:
                db.execute(text(f"UPDATE {webos_table('upload_table')} SET header_source_table_id=:owner WHERE table_id=:id"),{'owner':int(candidate),'id':table_id})
                return int(candidate)
    if header_rows:
        db.execute(text(f"INSERT INTO {webos_table('header_library')} (table_id,column_index,source_column_index,original_header,cedant_code,dataset_type) VALUES (:table_id,:column_index,:source_column_index,:original_header,:cedant_code,:dataset_type)"),[{'table_id':table_id,'cedant_code':cedant_code,'dataset_type':dataset_type,**r} for r in header_rows])
    return table_id

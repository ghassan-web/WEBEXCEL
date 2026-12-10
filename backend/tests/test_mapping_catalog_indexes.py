"""Offline regression tests: extract functions without importing app/.env or DB."""
import ast
from pathlib import Path
import re
import unittest
from typing import Optional


class HttpError(Exception):
    def __init__(self, status_code, detail):
        self.status_code, self.detail = status_code, detail


class Result:
    def __init__(self, rows=(), scalar_value=0):
        self.rows, self.scalar_value = list(rows), scalar_value
    def mappings(self): return self
    def all(self): return self.rows
    def scalar(self): return self.scalar_value
    def first(self): return self.rows[0] if self.rows else None
    def __iter__(self): return iter(self.rows)


class Database:
    def __init__(self, headers=(), history=()):
        self.headers, self.history = list(headers), list(history)
        self.calls, self.committed = [], False
    def execute(self, query, parameters=None):
        self.calls.append((query, parameters))
        if 'SELECT h.original_header, h.column_index' in query:
            return Result([
                r for r in self.headers
                if r.get('cedant_code', parameters['cedant_code']) == parameters['cedant_code']
                and r.get('dataset_type', parameters['dataset_type']) == parameters['dataset_type']
                and ('table_id' not in parameters or r.get('table_id', parameters['table_id']) == parameters['table_id'])
            ])
        if 'SELECT m.mapping_version, f.field_name' in query:
            return Result(self.history)
        if 'SELECT cedant_code FROM' in query: return Result([{'cedant_code':'LC011'}])
        return Result()
    def commit(self): self.committed = True


def load_functions():
    local = Path(__file__).with_name('master.py')
    source = local if local.exists() else Path(__file__).resolve().parents[1] / 'app/routers/master.py'
    tree = ast.parse(source.read_text(encoding='utf-8-sig'))
    names = {
        '_is_unnamed_header', '_header_library_key', '_unnamed_header_column_index',
        '_resolve_mapping_catalog_indexes', '_refresh_mapping_catalog_indexes',
        '_mapping_field_ids', '_normalize_mapping_value', '_mapping_fingerprint',
        '_column_mapping_rules', '_find_identical_mapping_version',
        '_select_mapping_version', '_select_legacy_mapping_version', 'add_mapping_version',
    }
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    for node in functions:
        node.decorator_list = []
        if node.name == 'add_mapping_version':
            node.args.defaults = []
            node.args.kw_defaults = [None for _ in node.args.kwonlyargs]
    ns = {
        'Session':object, 'Optional':Optional, 're':re, 'HTTPException':HttpError,
        'text':lambda sql:sql, 'webos_table':lambda key:'public.'+key,
        '_dataset_type':lambda dataset:dataset.strip().upper(),
        '_mapping_table_for_dataset':lambda dataset:'public.mapping_infopack' if dataset.upper()=='INFOPACK' else 'public.mapping_cedant',
        '_validate_required_mapping_catalog':lambda *args:None,
        '_synchronize_mapping_table_identity':lambda *args:None,
        '_table_headers':lambda *args:['Other', 'DocNo'],
        '_mapping_key':lambda value:value.strip().lower(),
        '_normalize_field_name':lambda value:value.strip().lower().replace(' ','_'),
        '_normalize_manual_mapping':lambda mapping,catalog:mapping,
    }
    exec(compile(ast.Module(body=functions,type_ignores=[]), str(source), 'exec'), ns)
    return ns


class MappingCatalogIndexTests(unittest.TestCase):
    def setUp(self):
        self.ns=load_functions()
        self.catalog=[{'field_id':3,'field_name':'loss_ref','default_source':'column'}]
        self.header={'original_header':'DocNo','column_index':13,'source_column_index':2,'table_id':102}
    def resolve(self,db,mapping,table_id=None,dataset='OS CEDANT'):
        return self.ns['_resolve_mapping_catalog_indexes'](db,'LC011',dataset,mapping,table_id)
    def test_catalog_not_source_position_and_scope(self):
        db=Database([self.header,dict(self.header,cedant_code='OTHER',column_index=99),dict(self.header,dataset_type='INFOPACK',column_index=88)])
        self.assertEqual(self.resolve(db,{'loss_ref':'DocNo'},102),{'loss_ref':13})
        query,params=db.calls[0]
        self.assertIn('h.table_id = :table_id',query)
        self.assertEqual(params,{'cedant_code':'LC011','dataset_type':'OS CEDANT','table_id':102})
    def test_case_spaces_and_repeated_catalog_entries(self):
        db=Database([self.header,dict(self.header,source_column_index=5)])
        self.assertEqual(self.resolve(db,{'loss_ref':'  DOCNO  '}),{'loss_ref':13})
    def test_missing_header_stays_null(self):
        self.assertEqual(self.resolve(Database(),{'loss_ref':'DocNo'}),{'loss_ref':None})
    def test_conflicting_catalog_rejected(self):
        with self.assertRaises(HttpError):
            self.resolve(Database([self.header,dict(self.header,column_index=99)]),{'loss_ref':'DocNo'})
    def test_unnamed_header_uses_catalog_at_current_sheet_position(self):
        db=Database([dict(self.header,original_header=None,column_index=25)])
        self.assertEqual(self.resolve(db,{'loss_ref':'Unnamed: 1'},102),{'loss_ref':25})
        self.assertEqual(self.resolve(db,{'loss_ref':'Unnamed: 1'}),{'loss_ref':None})
    def select(self,dataset,history=()):
        db=Database([self.header],history)
        context={'dataset_type':dataset,'cedant_code':'LC011','uploaded_by':'tester'}
        result=self.ns['_select_mapping_version'](db,context,102,{'loss_ref':'DocNo'},self.catalog)
        return db,result
    def test_new_os_cedant_version_uses_catalog(self):
        db,result=self.select('OS CEDANT')
        inserts=[p for q,p in db.calls if q.startswith('INSERT INTO')]
        self.assertEqual(result,(1,True))
        self.assertEqual(inserts[0][0]['column_index'],13)
    def test_new_infopack_version_uses_catalog(self):
        db,result=self.select('INFOPACK')
        inserts=[p for q,p in db.calls if q.startswith('INSERT INTO')]
        self.assertEqual(result,(1,True))
        self.assertEqual(inserts[0][0]['column_index'],13)
        self.assertTrue(any('INSERT INTO public.mapping_infopack' in q for q,p in db.calls))
    def test_reused_versions_backfill_null_for_both_datasets(self):
        for dataset in ['OS CEDANT','INFOPACK']:
            with self.subTest(dataset=dataset):
                db,result=self.select(dataset,[{'mapping_version':2,'field_name':'loss_ref','header_name':'DocNo','column_index':None}])
                self.assertEqual(result,(2,False))
                updates=[p for q,p in db.calls if q.startswith('UPDATE')]
                self.assertEqual(updates[0][0]['column_index'],13)
                self.assertEqual(updates[0][0]['mapping_version'],2)
                self.assertFalse(any(q.startswith('INSERT INTO') for q,p in db.calls))
    def test_missing_lookup_does_not_clear_existing_indexes(self):
        db=Database()
        self.ns['_refresh_mapping_catalog_indexes'](db,{'cedant_code':'LC011','dataset_type':'INFOPACK'},2,{'loss_ref':'DocNo'},self.catalog,{'loss_ref':None})
        self.assertEqual(db.calls,[])
    def test_mapping_rules_endpoint_uses_catalog_for_both_datasets(self):
        self.ns['_load_field_catalog']=lambda *args:self.catalog
        for dataset in ['OS CEDANT','INFOPACK']:
            with self.subTest(dataset=dataset):
                db=Database([self.header])
                self.ns['add_mapping_version']({'dataset_type':dataset,'cedant_code':'LC011','mapping':{'loss_ref':'DocNo'}},db,'tester')
                inserts=[p for q,p in db.calls if q.startswith('INSERT INTO')]
                self.assertEqual(inserts[0][0]['column_index'],13)
                self.assertTrue(db.committed)


if __name__ == '__main__': unittest.main(verbosity=2)

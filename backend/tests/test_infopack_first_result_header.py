"""Exercise actual field resolver, schema ensure, and writer without app/.env imports."""
import ast
from pathlib import Path
import re
from types import SimpleNamespace
import unittest
import test_infopack_sql_upload as harness


def service_path():
    local=Path(__file__).parent/'cedant_result_schema.py'
    return local if local.exists() else Path(__file__).parent.parent/'app/services/cedant_result_schema.py'


class DB(harness.Database):
    def __init__(self, schema, history=(), successful=()):
        super().__init__()
        self.schema=dict(schema)
        self.columns=set(schema)
        self.history=history
        self.successful=successful

    def execute(self, sql, params=None):
        sql=str(sql)
        if 'SELECT EXISTS' in sql:
            self.calls.append((sql,params))
            return harness.Result(scalar=True)
        if 'SELECT f.field_name, m.header_name' in sql:
            self.calls.append((sql,params))
            rows=self.successful if 'confirmed_at IS NOT NULL' in sql else self.history
            return harness.Result(rows=rows)
        if sql.startswith('ALTER TABLE'):
            match=re.search(r'ADD COLUMN (?:IF NOT EXISTS )?"([^"]+)" (.+)',sql)
            if match:
                name,kind=match.groups()
                self.schema.setdefault(name,{'udt_name':'numeric' if kind.startswith('NUMERIC') else 'text'})
                self.columns.add(name)
        return super().execute(sql,params)


class FirstResultHeaderTests(unittest.TestCase):
    def setUp(self):
        self.h=harness.InfopackSqlUploadTests()
        self.h.setUp()
        ns={'Session':object,'HTTPException':harness.HttpError,'text':lambda s:s,
            'RESULT_SCHEMA':'public','webos_table':lambda s:'public.webos_'+s}
        tree=ast.parse(service_path().read_text(encoding='utf-8-sig'))
        names={'RESULT_METADATA_COLUMNS','RESERVED_RESULT_COLUMNS','RESULT_METADATA_TYPES','FIELD_SQL_TYPES'}
        assignments=[n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id in names for t in n.targets)]
        funcs={'result_column_name','sql_type_for_field','resolve_result_columns','ensure_result_table','_quoted_table'}
        nodes=assignments+[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in funcs]
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(service_path()),'exec'),ns)
        ns['_table_columns']=lambda db,name:db.schema
        ns['_has_unique_upload_row']=lambda *a:True
        ns['_foreign_keys']=lambda *a:set()
        ns['REQUIRED_FOREIGN_KEYS']=set()
        self.ns=ns
        self.metadata={name:{'udt_name':kind,'is_nullable':'YES' if name=='class_code' else 'NO',
                             'is_identity':'YES' if name=='id' else 'NO',
                             'column_default':'DEFAULT'} for name,kind in ns['RESULT_METADATA_TYPES'].items()}

    def resolve(self,db,mapping):
        catalog=[{'field_name':f,'default_source':'column','data_type':'decimal' if f=='gross' else 'text'} for f in mapping]
        result=self.ns['resolve_result_columns'](db,table_name='webos_claim_infopack_aca',cedant_code='LC011',mapping=mapping,catalog=catalog,dataset_type='INFOPACK')
        return result,catalog

    def test_first_successful_gross_header_is_reused_for_a_different_source(self):
        db=DB({**self.metadata,'FIRST GROSS':{'udt_name':'numeric'}},
              history=[{'field_name':'gross','header_name':'CONFIGURED BUT UNUSED'}],
              successful=[{'field_name':'gross','header_name':'FIRST GROSS'}])
        result,_=self.resolve(db,{'gross':'AMOUNT 100%'})
        self.assertEqual(result,{'gross':'FIRST GROSS'})

    def test_currency_column_is_never_reused_for_gross(self):
        db=DB({**self.metadata,'GROSS CLAIM / Curr':{'udt_name':'text'}},
              history=[{'field_name':'currency','header_name':'GROSS CLAIM / Curr'},
                       {'field_name':'gross','header_name':'GROSS CLAIM / AMOUNT 100%'}],
              successful=[{'field_name':'currency','header_name':'GROSS CLAIM / Curr'}])
        result,catalog=self.resolve(db,{'gross':'AMOUNT 100%','currency':'Curr'})
        self.assertEqual(result,{'gross':'AMOUNT 100%','currency':'GROSS CLAIM / Curr'})
        self.ns['ensure_result_table'](db,table_name='webos_claim_infopack_aca',mapping=result,catalog=catalog,dataset_type='INFOPACK')
        self.assertEqual(db.schema['AMOUNT 100%']['udt_name'],'numeric')
        self.assertEqual(db.schema['GROSS CLAIM / Curr']['udt_name'],'text')

    def test_existing_first_mapping_is_compatible_without_upload_history(self):
        db=DB({**self.metadata,'Gross Original':{'udt_name':'numeric'}},
              history=[{'field_name':'gross','header_name':'GROSS ORIGINAL'}])
        result,_=self.resolve(db,{'gross':'AMOUNT 100%'})
        self.assertEqual(result,{'gross':'Gross Original'})

    def test_first_upload_uses_current_header_not_an_unused_mapping(self):
        db=DB(self.metadata,history=[{'field_name':'gross','header_name':'UNUSED'}])
        result,_=self.resolve(db,{'gross':'AMOUNT 100%'})
        self.assertEqual(result,{'gross':'AMOUNT 100%'})

    def test_real_writer_and_schema_put_later_values_in_first_column(self):
        db=DB({**self.metadata,'FIRST GROSS':{'udt_name':'numeric'},'FIRST REF':{'udt_name':'text'}},
              history=[{'field_name':'gross','header_name':'UNUSED'}, {'field_name':'loss_ref','header_name':'FIRST REF'}],
              successful=[{'field_name':'gross','header_name':'FIRST GROSS'}, {'field_name':'loss_ref','header_name':'FIRST REF'}])
        self.h.master['resolve_result_columns']=self.ns['resolve_result_columns']
        self.h.master['ensure_result_table']=self.ns['ensure_result_table']
        self.h.master['load_header_library_columns']=lambda *a,**kw:[]
        data={'New Ref':'CLM1','AMOUNT 100%':'50000'}
        self.h.master['_write_cedant_result_rows'](db,cedant_code='LC011',table_id=102,month=9,year=2026,
            file_name='second.xlsx',sheet_name='Claims',mapping={'loss_ref':'New Ref','gross':'AMOUNT 100%'},
            catalog=[{'field_name':'loss_ref','default_source':'column','data_type':'text'},
                     {'field_name':'gross','default_source':'column','data_type':'decimal'}],
            rows=[(data,{'gross':50000},2)],dataset_type='INFOPACK',treaty_type='PROPORTIONAL')
        sql,params=next((q,p) for q,p in db.calls if q.startswith('INSERT INTO'))
        columns=re.findall(r'"([^\"]+)"',sql.split(' VALUES ')[0])[2:]
        saved=dict(zip(columns,params[0].values()))
        self.assertEqual(saved['FIRST GROSS'],50000)
        self.assertEqual(saved['FIRST REF'],'CLM1')
        self.assertNotIn('AMOUNT 100%',db.schema)
        self.assertNotIn('UNUSED',db.schema)


if __name__=='__main__': unittest.main()

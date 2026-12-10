"""Offline upload regressions. Never imports models/database or reads .env."""
import ast
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from io import BytesIO
from itertools import chain, islice
import math
from numbers import Number
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Iterator, Optional, Tuple
import unittest

import numpy as np
import openpyxl
import pandas as pd


class HttpError(Exception):
    def __init__(self, status_code, detail):
        self.status_code, self.detail = status_code, detail
        super().__init__(detail)


def paths():
    local=Path(__file__).parent
    if (local/'master.py').exists():
        return local/'master.py',local/'excel_service.py'
    backend=local.parent
    return backend/'app/routers/master.py',backend/'app/services/excel_service.py'


def functions(path, names, ns):
    tree=ast.parse(path.read_text(encoding='utf-8-sig'))
    nodes=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(path),'exec'),ns)
    return ns


class Result:
    def __init__(self, rows=(), scalar=None, rowcount=0):
        self.rows,self.value,self.rowcount=rows,scalar,rowcount
    def all(self): return self.rows
    def scalar(self): return self.value
    def scalar_one(self): return self.value
    def mappings(self): return self
    def __iter__(self): return iter(self.rows)


class Database:
    def __init__(self):
        self.calls=[]
        self.columns=set()
        self.preparer=SimpleNamespace(quote=lambda s:'"'+s.replace('"','""')+'"',quote_schema=lambda s:'"'+s+'"')
    def get_bind(self): return SimpleNamespace(dialect=SimpleNamespace(identifier_preparer=self.preparer))
    def execute(self,sql,parameters=None):
        self.calls.append((str(sql),parameters))
        if 'SELECT cedant_short_name' in sql: return Result(scalar='ACA')
        if 'SELECT column_name FROM information_schema.columns' in sql:
            return Result(rows=[(x,) for x in self.columns])
        if sql.startswith('ALTER TABLE') and 'treaty_type' in sql: self.columns.add('treaty_type')
        if sql.startswith('INSERT INTO'): return Result(rowcount=len(parameters) if isinstance(parameters,list) else 1)
        if sql.startswith('DELETE FROM'): return Result(rowcount=0)
        return Result()


class InfopackSqlUploadTests(unittest.TestCase):
    def setUp(self):
        master,excel=paths()
        base={'Session':object,'Optional':Optional,'Iterator':Iterator,'Tuple':Tuple,'Decimal':Decimal,'InvalidOperation':InvalidOperation,'date':date,'datetime':datetime,'time':time,'Number':Number,'re':re,'pd':pd,'np':np,'math':math,'BytesIO':BytesIO,'islice':islice,'chain':chain,'HTTPException':HttpError,'text':lambda s:s,'webos_table':lambda s:'public.webos_'+s,'RESULT_SCHEMA':'public','RAW_CELL_INSERT_BATCH_SIZE':1000}
        self.excel=functions(excel,{'_sanitize','_raw_excel_cell_type','_excel_header_names','_select_header_row','_hierarchical_header_rows','_combined_header_values','_extract_sheet_metadata','_ingest_excel_raw_openpyxl'},dict(base))
        self.master=functions(master,{'_normalize_treaty_type','_parse_decimal','_parse_dol','_normalize_mapping_value','_duplicate_header_family','_raw_value','_build_workflow_infopack_row','_validate_infopack_rows','_iter_raw_cell_rows','_build_raw_cell_rows','_insert_raw_cell_rows','_write_cedant_result_rows'},dict(base))
        self.master['INFOPACK_FIELD_LABELS']={'dol':'DOL','gross':'Gross','surplus_outstanding':'Surplus Outstanding','qs_outstanding':'QS Outstanding'}
        self.master['_normalize_cob']=lambda db,value:('01','PROPERTY') if value else (None,None)
        self.master['_cedant_result_table_name']=lambda short,dataset:'webos_claim_'+('infopack' if dataset=='INFOPACK' else 'cedant')+'_'+short.lower()
        self.metadata={'id','cedant_code','class_code','upload_table_id','excel_row_number','reporting_month','reporting_year','file_name','sheet_name','created_at','treaty_type'}
        self.ctx={'cedant_code':'LC011','reporting_month':9,'reporting_year':2026,'file_name':'prop2026.xlsx','sheet_name':'Claims'}
        self.mapping={'loss_ref':'Claim No','dol':'DOL','insured':'Insured','class_code':'COB','gross':'Gross','currency':'Currency','surplus_outstanding':'Surplus','qs_outstanding':'QS'}
        types={'dol':'date','gross':'decimal','surplus_outstanding':'decimal','qs_outstanding':'decimal'}
        self.catalog=[{'field_name':k,'data_type':types.get(k,'text'),'default_source':'column'} for k in self.mapping]
    def parse(self,rows,merges=(),infopack=True):
        w=openpyxl.Workbook();s=w.active;s.title='Claims'
        for row in rows:s.append(row)
        for area in merges:s.merge_cells(area)
        stream=BytesIO();w.save(stream);stream.seek(0)
        loaded=openpyxl.load_workbook(stream,read_only=True,data_only=True)
        try:return self.excel['_ingest_excel_raw_openpyxl'](loaded,'Claims',infopack_headers=infopack)
        finally:loaded.close()
    def normalize(self,data,row=2):
        return self.master['_build_workflow_infopack_row'](Database(),data,self.mapping,self.ctx,row)
    def write(self,rows,replace=False,dataset='INFOPACK',mapping=None,treaty_type='PROPORTIONAL'):
        db=Database();mapping=mapping or self.mapping
        self.master['resolve_result_columns']=lambda db,**kw:{f:h for f,h in kw['mapping'].items() if f!='class_code'}
        self.master['load_header_library_columns']=lambda db,**kw:[{'table_id':102,'original_header':h} for h in mapping.values()]
        def ensure(db,**kw):
            self.assertEqual(kw['dataset_type'],dataset)
            db.columns=self.metadata|set(kw['mapping'].values())
        self.master['ensure_result_table']=ensure
        self.master['_delete_cedant_result_period']=lambda *a,**kw:0
        result=self.master['_write_cedant_result_rows'](db,cedant_code='LC011',table_id=102,month=9,year=2026,file_name='prop2026.xlsx',sheet_name='Claims',mapping=mapping,catalog=self.catalog,rows=rows,replace_period=replace,dataset_type=dataset,treaty_type=treaty_type if dataset=='INFOPACK' else None)
        return db,result
    def test_flat_headers_are_preserved(self):
        parsed=self.parse([['Claim No','DOL','Insured','Gross','Surplus','QS'],['00123',date(2026,1,1),'PT A',50000,20000,30000]])
        self.assertEqual(parsed['columns'],['Claim No','DOL','Insured','Gross','Surplus','QS'])
        self.assertEqual(parsed['rows'][0]['data']['Claim No'],'00123')
        self.assertEqual(parsed['rows'][0]['excel_row'],2)
    def test_merged_group_retains_child_headers_without_global_renaming(self):
        parsed=self.parse([['Claim No','DOL','Insured','SPREADING',None],[None,None,None,'QS','1st Surplus'],['00123',date(2026,1,1),'PT A',20000,30000]],['A1:A2','B1:B2','C1:C2','D1:E1'])
        self.assertEqual(parsed['columns'],['Claim No','DOL','Insured','QS','1st Surplus'])
        self.assertEqual(parsed['total_rows'],1)
        self.assertEqual(parsed['rows'][0]['excel_row'],3)
    def test_os_cedant_keeps_existing_header_behavior(self):
        raw=pd.DataFrame([['Claim No','DOL','Insured','SPREADING',None],[None,None,None,'QS','1st Surplus'],['00123','2026-01-01','PT A',20000,30000]])
        self.assertEqual(self.excel['_hierarchical_header_rows'](raw),(0,0))
        self.assertEqual(self.excel['_hierarchical_header_rows'](raw,infopack_headers=True),(0,1))
    def test_date_text_is_not_consumed_as_header(self):
        parsed=self.parse([['Claim No','DOL','Insured','Surplus'],['C1','01/01/2026','PT A',30000]])
        self.assertEqual(parsed['total_rows'],1)
    def test_raw_storage_is_scalar_and_keeps_leading_zero_reference(self):
        parsed=self.parse([['Claim No','DOL','Insured','Surplus'],['00123',date(2026,1,1),'PT A',30000]])
        db=Database()
        self.master['_insert_raw_cell_rows'](db,102,'LC011',parsed['columns'],parsed['rows'])
        sql,params=db.calls[0]
        self.assertIn('public.webos_raw_rows',sql)
        self.assertEqual(params['cell_value_0'],'00123')
        self.assertTrue(all(v is None or isinstance(v,(str,int)) for v in params.values()))
        self.assertNotIn('json',sql.lower())
    def test_normalizes_both_treaty_amounts(self):
        row=self.normalize({'Claim No':'00123','DOL':'01/01/2026','Gross':'50,000.00','Surplus':'20,000.00','QS':'30,000.00'})
        self.assertEqual(row['surplus_outstanding'],Decimal('20000'))
        self.assertEqual(row['qs_outstanding'],Decimal('30000'))
        self.assertEqual(row['loss_ref'],'00123')
    def test_invalid_components_become_null_without_blocking_upload(self):
        data={'Claim No':'00123','DOL':'12 Oktober 2023','Gross':'AMOUNT','Surplus':'SPL','QS':'QIAS'}
        row=self.normalize(data)
        self.master['_validate_infopack_rows']({2:row},row_numbers_are_excel=True)
        for field in ['gross','surplus_outstanding','qs_outstanding']:
            self.assertIsNone(row[field])
        db,_=self.write([(data,row,2)])
        sql,params=next((q,p) for q,p in db.calls if q.startswith('INSERT INTO'))
        columns=re.findall(r'"([^"]+)"',sql.split(' VALUES ')[0])[2:]
        saved=dict(zip(columns,params[0].values()))
        self.assertIsNone(saved['Gross'])
        self.assertIsNone(saved['Surplus'])
        self.assertIsNone(saved['QS'])
        self.assertEqual(saved['DOL'],date(2023,10,12))
        archive=Database()
        self.master['_insert_raw_cell_rows'](archive,102,'LC011',list(data),[{'data':data,'excel_row':2}])
        archived=archive.calls[0][1].values()
        for label in ['AMOUNT','SPL','QIAS']:
            self.assertIn(label,archived)

    def test_invalid_dol_still_blocks_upload(self):
        row=self.normalize({'Claim No':'00123','DOL':'NOT A DATE','Gross':'AMOUNT'})
        with self.assertRaises(HttpError) as error:
            self.master['_validate_infopack_rows']({2:row},row_numbers_are_excel=True)
        self.assertIn('DOL',error.exception.detail)
        self.assertNotIn('Gross',error.exception.detail)

    def test_invalid_optional_policy_date_becomes_null(self):
        self.catalog.append({'field_name':'policy_comm_date','data_type':'date','default_source':'column'})
        mapping={**self.mapping,'policy_comm_date':'Inception'}
        data={'Claim No':'C1','DOL':'12 Oktober 2023','Inception':'SUBHEADER'}
        db,_=self.write([(data,self.normalize(data),2)],mapping=mapping)
        sql,params=next((q,p) for q,p in db.calls if q.startswith('INSERT INTO'))
        columns=re.findall(r'"([^"]+)"',sql.split(' VALUES ')[0])[2:]
        saved=dict(zip(columns,params[0].values()))
        self.assertIsNone(saved['Inception'])

    def test_single_component_missing_values_and_zero_are_valid(self):
        row=self.normalize({'Claim No':'00123','DOL':'01/01/2026','QS':'0'})
        self.master['_validate_infopack_rows']({2:row},row_numbers_are_excel=True)
        self.assertIsNone(row['surplus_outstanding'])
        self.assertEqual(row['qs_outstanding'],Decimal(0))
    def test_writes_source_named_columns_to_infopack_aca(self):
        data={'Claim No':'00123','DOL':'01/01/2026','Insured':'PT A','COB':'PROPERTY','Gross':'50000','Surplus':'20000','QS':'30000','Currency':'IDR'}
        db,result=self.write([(data,self.normalize(data),2)])
        self.assertEqual(result,('webos_claim_infopack_aca',1,0))
        sql,params=next((q,p) for q,p in db.calls if q.startswith('INSERT INTO'))
        self.assertIn('"public"."webos_claim_infopack_aca"',sql)
        self.assertIn('"Claim No"',sql)
        self.assertIn('"Surplus"',sql)
        self.assertIn('DO UPDATE SET',sql)
        self.assertTrue(all(not isinstance(v,(dict,list)) for v in params[0].values()))
        self.assertIn(Decimal('20000'),params[0].values())
        self.assertIn(date(2026,1,1),params[0].values())
    def test_reupload_scopes_replacement_to_claim_period_and_type(self):
        data={'Claim No':'C1','DOL':'01/01/2026','QS':'30'}
        db,result=self.write([(data,self.normalize(data),2)],replace=True)
        sql,params=next((q,p) for q,p in db.calls if q.startswith('DELETE FROM'))
        self.assertIn('target.treaty_type = :treaty_type',sql)
        self.assertIn('target.reporting_month = :month',sql)
        self.assertIn('target.reporting_year = :year',sql)
        self.assertIn('target.cedant_code = :cedant_code',sql)
        self.assertEqual(params['claim_refs'],['C1'])
        self.assertEqual(params['treaty_type'],'PROPORTIONAL')
        self.assertNotIn('file_name = :file_name',sql)
    def test_cedant_reconfirmation_updates_existing_upload_row(self):
        data={'DocNo':'C1','OS':'30'}
        db,result=self.write([(data,{'outstanding':Decimal(30)},2)],dataset='OS CEDANT',mapping={'loss_ref':'DocNo','outstanding':'OS'})
        sql,_=next((q,p) for q,p in db.calls if q.startswith('INSERT INTO'))
        self.assertIn('DO UPDATE SET',sql)
    def test_optional_json_scan_archive_is_disabled_for_infopack(self):
        source=paths()[0].read_text(encoding='utf-8-sig')
        self.assertIn('if not is_infopack and _optional_table_exists(db, "master_scanned_schemas"):',source)
        self.assertIn('dataset_type != "INFOPACK"\n        and _optional_table_exists',source)
        self.assertNotIn('applied_mapping',source)


if __name__=='__main__':unittest.main(verbosity=2)

"""Offline storage regressions: no app import, credentials, network, or live DB."""
import ast
from pathlib import Path
import re
from unittest.mock import patch
import unittest
import test_infopack_sql_upload as harness


class Storage(harness.Database):
    def __init__(self, rows):
        super().__init__()
        self.stored = list(rows)
        self.batch = {10: 1, 11: 2, 102: 3, 103: 3}

    def execute(self, sql, parameters=None):
        sql = str(sql)
        if sql.startswith('DELETE FROM'):
            self.calls.append((sql, parameters))
            # Assert all identity restrictions exist before simulating execution.
            for predicate in ['target.cedant_code = :cedant_code',
                              'target.reporting_month = :month',
                              'target.reporting_year = :year',
                              'ANY(CAST(:claim_refs AS TEXT[]))',
                              'old_sheet.batch_id = current_sheet.batch_id']:
                assert predicate in sql, predicate
            def matches(row):
                return (row['cedant_code'] == parameters['cedant_code']
                        and row['reporting_month'] == parameters['month']
                        and row['reporting_year'] == parameters['year']
                        and row['Claim No'].strip() in parameters['claim_refs']
                        and (parameters['treaty_type'] is None or row['treaty_type'] == parameters['treaty_type'])
                        and self.batch[row['upload_table_id']] != self.batch[parameters['table_id']])
            count = len(self.stored)
            self.stored = [row for row in self.stored if not matches(row)]
            return harness.Result(rowcount=count-len(self.stored))
        if sql.startswith('INSERT INTO'):
            columns = re.findall(r'"([^"]+)"', sql.split(' VALUES ')[0])[2:]
            for param in parameters:
                row = dict(zip(columns, param.values()))
                self.stored = [old for old in self.stored if
                               (old['upload_table_id'],old.get('excel_row_number')) !=
                               (row['upload_table_id'],row['excel_row_number'])]
                self.stored.append(row)
        return super().execute(sql, parameters)


def old(ref, **overrides):
    return dict({'Claim No':ref,'cedant_code':'LC011','reporting_month':9,
                 'reporting_year':2026,'treaty_type':'PROPORTIONAL',
                 'upload_table_id':10,'excel_row_number':1}, **overrides)


class ClaimReplacementTests(unittest.TestCase):
    def setUp(self):
        self.writer = harness.InfopackSqlUploadTests()
        self.writer.setUp()

    def save(self, existing, incoming, dataset='INFOPACK', treaty_type='PROPORTIONAL'):
        db = Storage(existing)
        rows = [( {'Claim No':ref,'QS':str(value)}, {'qs_outstanding':value}, i+2)
                for i,(ref,value) in enumerate(incoming)]
        with patch.object(harness,'Database',return_value=db):
            _, result = self.writer.write(rows, dataset=dataset, treaty_type=treaty_type)
        return db, result

    def test_different_loss_ref_appends_without_removing_old_claim(self):
        db,_ = self.save([old('A')],[('B',20)])
        self.assertEqual([r['Claim No'] for r in db.stored],['A','B'])

    def test_same_loss_ref_replaces_even_when_filename_changes(self):
        db,result = self.save([old('A'),old('B',excel_row_number=2)],[('A',20)])
        self.assertEqual([r['Claim No'] for r in db.stored],['B','A'])
        self.assertEqual(result[2],1)

    def test_other_period_cedant_and_treaty_type_survive(self):
        existing=[old('A',reporting_month=8),old('A',reporting_year=2025),
                  old('A',cedant_code='OTHER'),old('A',treaty_type='NON-PROPORTIONAL')]
        db,result=self.save(existing,[('A',20)])
        self.assertEqual(len(db.stored),5)
        self.assertEqual(result[2],0)

    def test_cedant_also_replaces_by_claim_without_period_wipe(self):
        db,result=self.save([old('A'),old('B',excel_row_number=2)],[('A',20)],dataset='OS CEDANT')
        self.assertEqual([r['Claim No'] for r in db.stored],['B','A'])
        self.assertEqual(result[2],1)

    def test_repeated_claim_detail_rows_in_new_sheet_are_retained(self):
        db,_=self.save([old('A')],[('A',20),('A',30)])
        self.assertEqual(len(db.stored),2)
        self.assertEqual([r['QS'] for r in db.stored],[20,30])

    def test_same_batch_other_sheet_is_not_deleted(self):
        db,result=self.save([old('A',upload_table_id=103)],[('A',20)])
        self.assertEqual(len(db.stored),2)
        self.assertEqual(result[2],0)

    def test_leading_zeros_are_not_collapsed(self):
        db,_=self.save([old('001'),old('1',excel_row_number=2)],[('001',20)])
        self.assertEqual([r['Claim No'] for r in db.stored],['1','001'])

    def test_old_unknown_type_is_preserved_instead_of_guessed(self):
        db,result=self.save([old('A',treaty_type=None)],[('A',20)])
        self.assertEqual(len(db.stored),2)
        self.assertEqual(result[2],0)

    def test_nonproportional_replaces_only_nonproportional(self):
        db,result=self.save([old('A'),old('A',treaty_type='NON-PROPORTIONAL',excel_row_number=2)],
                            [('A',20)],treaty_type='NON-PROPORTIONAL')
        self.assertEqual([r['treaty_type'] for r in db.stored],['PROPORTIONAL','NON-PROPORTIONAL'])
        self.assertEqual(result[2],1)

    def test_missing_type_is_rejected_before_sql(self):
        db=Storage([])
        with patch.object(harness,'Database',return_value=db):
            with self.assertRaises(harness.HttpError):
                self.writer.write([({'Claim No':'A'}, {}, 2)],treaty_type=None)
        self.assertEqual(db.calls,[])

    def test_identical_workbook_classification_is_hash_and_period_scoped(self):
        source=harness.paths()[0].read_text(encoding='utf-8-sig')
        node=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='_classify_identical_infopack_batches')
        ns={'Session':object,'Optional':harness.Optional,'text':lambda s:s,
            'webos_table':lambda s:'public.webos_'+s}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'helper','exec'),ns)
        db=harness.Database()
        kwargs=dict(cedant_code='LC011',month=9,year=2026,file_hash='exact-hash',treaty_type='PROPORTIONAL')
        ns['_classify_identical_infopack_batches'](db,**kwargs)
        sql,params=db.calls[0]
        for predicate in ["dataset_type = 'INFOPACK'",'cedant_code = :cedant_code',
                          'reporting_month = :month','reporting_year = :year',
                          'file_hash = :file_hash','treaty_type IS NULL']:
            self.assertIn(predicate,sql)
        self.assertEqual(params['file_hash'],'exact-hash')
        kwargs['treaty_type']=None
        ns['_classify_identical_infopack_batches'](db,**kwargs)
        self.assertEqual(len(db.calls),1)

    def test_type_validation_does_not_silently_default(self):
        normalize=self.writer.master['_normalize_treaty_type']
        self.assertEqual(normalize('non proportional'),'NON-PROPORTIONAL')
        self.assertEqual(normalize('proportional'),'PROPORTIONAL')
        self.assertIsNone(normalize(None))
        with self.assertRaises(harness.HttpError): normalize('UNKNOWN')

    def test_master_period_helper_only_locks_never_deletes(self):
        source=harness.paths()[0].read_text(encoding='utf-8-sig')
        node=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='_replace_cedant_master_period')
        locks=[]
        ns={'Session':object,'CEDANT_TABLE':'master','_lock_upload_period':lambda *a,**kw:locks.append(kw)}
        exec(compile(ast.Module(body=[node],type_ignores=[]),'helper','exec'),ns)
        self.assertEqual(ns['_replace_cedant_master_period'](object(),cedant_code='LC011',month=9,year=2026,batch_id=3),(0,False))
        self.assertEqual(len(locks),1)


if __name__=='__main__': unittest.main()

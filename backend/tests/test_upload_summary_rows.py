"""Offline summary-row tests; no application import, .env read, or database."""
import ast
from pathlib import Path
import re
import unittest


def source_path():
    local=Path(__file__).with_name('master.py')
    return local if local.exists() else Path(__file__).resolve().parents[1]/'app/routers/master.py'


class UploadSummaryRowTests(unittest.TestCase):
    def setUp(self):
        self.tree=ast.parse(source_path().read_text(encoding='utf-8-sig'))
        names={'_normalize_mapping_value','_duplicate_header_family','_raw_value','_is_summary_label','_is_claim_summary_row','_is_infopack_summary_row'}
        nodes=[n for n in self.tree.body if isinstance(n,ast.FunctionDef) and n.name in names]
        self.ns={'re':re,'_find_doc_no':lambda d:d.get('Claim No','')}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),str(source_path()),'exec'),self.ns)
        self.mapping={'loss_ref':'Claim No','insured':'Insured','outstanding':'OS'}
    def check(self,data,expected):
        for name in ['_is_claim_summary_row','_is_infopack_summary_row']:
            with self.subTest(function=name,data=data):
                self.assertEqual(self.ns[name](data,self.mapping),expected)
    def test_total_in_unmapped_last_column(self):
        self.check({'Claim No':'','OS':'300','Unmapped remarks':'TOTAL'},True)
    def test_total_in_claim_ref_is_not_a_real_reference(self):
        self.check({'Claim No':'TOTAL','OS':'300'},True)
    def test_subtotal_and_grand_total_and_currency_labels(self):
        for label in ['SUBTOTAL','SUB TOTAL','GRAND TOTAL','TOTAL AMOUNT','Total: IDR','TOTAL 2020','Sub-total USD']:
            self.check({'Claim No':'','OS':'300','Remarks':label},True)
    def test_summary_labels_work_in_middle_and_end_of_sheet(self):
        rows=[{'Claim No':'C1','OS':'100'},{'Claim No':'','OS':'100','Remarks':'SUBTOTAL'},{'Claim No':'C2','OS':'200'},{'Claim No':'','OS':'300','Remarks':'GRAND TOTAL'}]
        kept=[r for r in rows if not self.ns['_is_claim_summary_row'](r,self.mapping)]
        self.assertEqual([r['Claim No'] for r in kept],['C1','C2'])
        self.assertEqual(sum(int(r['OS']) for r in kept),300)
    def test_valid_zero_claim_and_missing_insured_are_kept(self):
        self.check({'Claim No':'C1','Insured':'','OS':0},False)
        self.check({'Claim No':'C1','OS':'0'},False)
    def test_valid_reference_protects_even_explicit_total_elsewhere(self):
        self.check({'Claim No':'C1','OS':'100','Remarks':'TOTAL'},False)
    def test_total_loss_description_is_not_summary(self):
        self.check({'Claim No':'','Insured':'PT TOTAL INDONESIA','OS':'100'},False)
        self.check({'Claim No':'','Remarks':'TOTAL LOSS OF VESSEL','OS':'100'},False)
        self.check({'Claim No':'','Remarks':'TOTAL LOSS','OS':'100'},False)
    def test_amount_word_alone_does_not_drop_claim(self):
        self.check({'Claim No':'','Remarks':'AMOUNT','OS':'100'},False)
    def test_sparse_unlabelled_rows_are_kept(self):
        self.check({'Claim No':'','Insured':'','Currency':'USD','OS':'500'},False)
    def test_negative_and_zero_totals_are_excluded(self):
        for value in ['0','-300']:
            self.check({'Claim No':'','OS':value,'Remarks':'SUBTOTAL'},True)
    def test_repeated_header_row_is_excluded(self):
        self.check({'Claim No':'Claim No','Insured':'Insured','OS':'OS'},True)
    def test_total_is_allowed_in_real_reference(self):
        self.check({'Claim No':'TOTAL123','OS':'100'},False)
    def test_legacy_without_mapping_uses_reference_fallback(self):
        self.assertFalse(self.ns['_is_claim_summary_row']({'Claim No':'C1','Note':'TOTAL'},{}))
    def test_both_confirmation_branches_share_filter_before_normalizing(self):
        fn=next(n for n in self.tree.body if isinstance(n,ast.FunctionDef) and n.name=='confirm_upload_table_mapping')
        loop=next(n for n in ast.walk(fn) if isinstance(n,ast.For) and ast.unparse(n.target)=='(data, metadata)')
        guard=loop.body[0]
        self.assertIsInstance(guard,ast.If)
        self.assertIn('_is_claim_summary_row(data, mapping)',ast.unparse(guard.test))
        self.assertIsInstance(guard.body[0],ast.Continue)
    def test_legacy_master_and_result_are_both_filtered(self):
        save=next(n for n in self.tree.body if isinstance(n,ast.FunctionDef) and n.name=='_save_master_upload')
        self.assertIn('_is_claim_summary_row(source_data, effective_col_map)',ast.unparse(save))
        upload=next(n for n in self.tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='upload_to_master')
        comprehensions=[n for n in ast.walk(upload) if isinstance(n,ast.ListComp) and '_extract_cedant_row' in ast.unparse(n)]
        self.assertEqual(len(comprehensions),2)
        self.assertTrue(all('_is_claim_summary_row' in ast.unparse(n.generators[0].ifs[0]) for n in comprehensions))


if __name__=='__main__':unittest.main(verbosity=2)

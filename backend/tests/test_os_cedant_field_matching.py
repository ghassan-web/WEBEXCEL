import importlib.util,unittest
from pathlib import Path
from decimal import Decimal
from datetime import date
path=Path(__file__).resolve().parent.parent/'app/services/os_cedant_matching.py'
spec=importlib.util.spec_from_file_location('engine',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
def row(amount,**kw):return {'cedant_code':'LC011','cedant_name':'ACA','year':2026,'month':9,'loss_ref':'00123','class_code':'01','dol':date(2026,1,2),'insured':'PT A','currency':'IDR','outstanding':amount,'os_rate':1,'table_name':'webos_claim_cedant_aca',**kw}
class Tests(unittest.TestCase):
 def run_match(self,i,e,fields=None,pov='cedant_vs_internal',**kw):return m.reconcile(i,e,fields or ['loss_ref'],pov,**kw)
 def test_one_to_many_no_double_count(self):
  x=self.run_match([row(50),row(40),row(30)],[row(300)])
  self.assertEqual([r['base_row']['flag_hitung'] for r in x['rows']],[1,0,0])
  self.assertEqual([r['variance'] for r in x['rows']],[250,-40,-30])
  self.assertEqual(x['summary']['total_variance_idr'],180)
  self.assertEqual(x['summary']['total_cedant_outstanding'],300)
 def test_internal_pov(self):
  x=self.run_match([row(50),row(40),row(30)],[row(300)],pov='internal_vs_cedant')
  self.assertEqual(x['summary']['total_variance'],-180)
  self.assertEqual(x['rows'][0]['base_row']['cedant_name_internal'],'ACA')
 def test_many_to_many(self):
  x=self.run_match([row(50),row(40)],[row(300),row(200)])
  self.assertEqual(x['total_rows'],4)
  self.assertEqual(sum(r['variance'] for r in x['rows']),410)
  self.assertEqual(x['summary']['total_master_outstanding'],90)
  self.assertEqual(x['summary']['total_cedant_outstanding'],500)
 def test_partial_blank_composite_key_never_matches(self):
  x=self.run_match([row(50,dol=None)],[row(300,dol=None)],fields=['loss_ref','dol'])
  self.assertEqual(x['rows'][0]['flag_match'],'NOT MATCHING')
  self.assertEqual(x['total_rows'],1)
 def test_invalid_ref_never_matches_and_stays_visible(self):
  for value in [None,'','0','TBA','TOTAL']:
   x=self.run_match([row(50,loss_ref=value)],[row(300,loss_ref=value)])
   self.assertEqual(x['rows'][0]['flag_match'],'NOT MATCHING')
 def test_company_and_period_are_mandatory(self):
  for kw in [{'month':10},{'year':2025},{'cedant_code':'LB003'}]:
   self.assertEqual(self.run_match([row(50,**kw)],[row(300)])['summary']['total_matched'],0)
 def test_broker_scope_retains_actual_cedant_name(self):
  x=self.run_match([row(50,cedant_code='LB003',cedant_name='ABB',scope_cedant_code='LC011')],[row(300)])
  self.assertEqual(x['summary']['total_matched'],1)
  self.assertEqual(x['rows'][0]['base_row']['cedant_name_internal'],'ABB')
 def test_cob_dol_and_date_normalization(self):
  x=self.run_match([row(50,loss_ref='OTHER',class_code='01',dol='2026-01-02 00:00:00')],[row(300,class_code='FIRE',dol='2 Januari 2026')],fields=['class_code','dol'],class_aliases={'fire':'01'})
  self.assertEqual(x['summary']['total_matched'],1)
 def test_ref_leading_zeros_and_punctuation_preserved(self):
  for ref in ['123','001-23']:
   self.assertEqual(self.run_match([row(50,loss_ref=ref)],[row(300)])['summary']['total_matched'],0)
  self.assertEqual(self.run_match([row(50,loss_ref=' AbC / 01 ')],[row(300,loss_ref='abc / 01')])['summary']['total_matched'],1)
 def test_zero_not_missing(self):
  x=self.run_match([row(0)],[row(0)])
  self.assertEqual(x['rows'][0]['base_row']['selisih'],0)
  self.assertEqual(x['rows'][0]['base_row']['flag_match'],'MATCHING')
 def test_idr_conversion(self):
  x=self.run_match([row(50,currency='USD',os_rate=16000)],[row(300,currency='USD',os_rate=None)])
  self.assertEqual(x['rows'][0]['base_row']['outstanding_cedant_idr'],4800000)
  self.assertEqual(x['summary']['total_variance_idr'],4000000)
 def test_different_currencies_not_subtracted_raw(self):
  x=self.run_match([row(50,currency='USD',os_rate=16000)],[row(300)])
  self.assertIsNone(x['rows'][0]['variance'])
  self.assertEqual(x['rows'][0]['base_row']['selisih_idr'],-799700)
 def test_missing_currency_and_rate_not_zero(self):
  x=self.run_match([row(50,currency='USD',os_rate=None)],[row(300,currency='USD')])
  self.assertIsNone(x['summary']['total_variance_idr'])
  self.assertIsNotNone(x['rows'][0]['base_row']['catatan'])
 def test_conflicting_currency_rates_do_not_pick_arbitrary_first(self):
  x=self.run_match([row(50,currency='USD',os_rate=16000),row(40,currency='USD',os_rate=17000)],[row(300,currency='USD')])
  self.assertIsNone(x['summary']['total_variance_idr'])
  self.assertIsNone(x['rows'][0]['base_row']['outstanding_cedant_idr'])
 def test_unknown_amount_not_zero(self):
  x=self.run_match([row(None)],[row(300)])
  self.assertIsNone(x['rows'][0]['variance'])
 def test_preview_summary_covers_all_rows(self):
  x=self.run_match([row(50),row(40)],[row(300)],limit=1)
  self.assertEqual(len(x['rows']),1);self.assertEqual(x['total_rows'],2)
  self.assertEqual(x['summary']['total_variance_idr'],210)
  self.assertTrue(x['summary']['truncated'])
 def test_broad_join_guard(self):
  with self.assertRaises(ValueError):self.run_match([row(1)]*3,[row(1)]*3,max_pairs=5)
 def test_decimal_math(self):
  x=self.run_match([row(Decimal('0.1')),row(Decimal('0.2'))],[row(Decimal('0.3'))])
  self.assertEqual(x['summary']['total_variance'],0)
 def test_inputs_not_mutated(self):
  i=[row(50)];e=[row(300)];before=repr((i,e));self.run_match(i,e);self.assertEqual(repr((i,e)),before)
class TemplateLayoutTests(unittest.TestCase):
 def test_user_150_one_to_many_example(self):
  common={'cedant_code':'LC011','year':2026,'month':9,'loss_ref':'001','currency':'IDR','os_rate':1,'table_name':'webos_claim_cedant_aca'}
  for pov in ['cedant_vs_internal','internal_vs_cedant']:
   one=[{**common,'outstanding':150}];many=[{**common,'outstanding':v} for v in [50,40,30]]
   x=m.reconcile(many if pov=='cedant_vs_internal' else one,one if pov=='cedant_vs_internal' else many,['loss_ref'],pov)
   self.assertEqual([r['base_row']['flag_hitung'] for r in x['rows']],[1,0,0])
   self.assertEqual([r['base_row']['selisih'] for r in x['rows']],[100,-40,-30])
   self.assertEqual(x['summary']['total_variance_idr'],30)
   self.assertEqual(x['base_columns'][-5:],['flag_match','match_at','flag_hitung','selisih','selisih_idr'])
   self.assertEqual(len(x['base_columns']),29)
   self.assertEqual(x['rows'][0]['base_row']['table_name'],'aca')

if __name__ == '__main__':unittest.main()



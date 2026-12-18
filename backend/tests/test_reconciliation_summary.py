"""Pure summary regressions. Never imports app settings or loads .env."""
import importlib.util,os,unittest
from pathlib import Path
root=Path(os.environ.get('RECONCILIATION_BACKEND',str(Path(__file__).resolve().parents[1])))
def load(name):
 spec=importlib.util.spec_from_file_location(name,root/'app/services'/f'{name}.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
engine=load('os_cedant_matching');basis=load('outstanding_basis')
def row(ref='A',**kw):return {'cedant_code':'ACA','year':2026,'month':9,'loss_ref':ref,'currency':'IDR','os_rate':1,**kw}
class SummaryTests(unittest.TestCase):
 def compare(self,pov='internal_vs_cedant',selection='both',limit=1000,internal=None,external=None):
  i=internal if internal is not None else [row(net=100,ourloss=200),row(net=50,ourloss=80),row('B',net=500,ourloss=600)]
  e=external if external is not None else [row(outstanding=120),row('C',outstanding=900)]
  return basis.reconcile_bases(i,selection,lambda rows:engine.reconcile(rows,e,['loss_ref'],pov,limit=limit))
 def test_internal_pov_scope_and_both_bases_are_separate(self):
  s=self.compare()['summary'];t=s['basis_totals'];self.assertEqual(t['outstanding_internal_idr_net'],650);self.assertEqual(t['outstanding_internal_idr_ourloss'],880);self.assertEqual(s['total_cedant_outstanding_idr'],120);self.assertEqual(t['selisih_idr_net'],530);self.assertEqual(t['selisih_idr_ourloss'],760)
 def test_external_pov_includes_all_cedant_and_only_matched_internal(self):
  s=self.compare('cedant_vs_internal')['summary'];t=s['basis_totals'];self.assertEqual(t['outstanding_internal_idr_net'],150);self.assertEqual(t['outstanding_internal_idr_ourloss'],280);self.assertEqual(s['total_cedant_outstanding_idr'],1020);self.assertEqual(t['selisih_idr_net'],870);self.assertEqual(t['selisih_idr_ourloss'],740)
 def test_matched_only_does_not_include_unmatched_500_or_900(self):
  for pov,sign in [('internal_vs_cedant',1),('cedant_vs_internal',-1)]:
   s=self.compare(pov)['summary']['basis_summaries'];self.assertEqual(s['net']['matched_totals'],{'internal_idr':150,'cedant_idr':120,'variance_idr':30*sign,'internal_rows':2,'cedant_rows':1});self.assertEqual(s['ourloss']['matched_totals']['variance_idr'],160*sign)
 def test_truncated_preview_uses_all_rows_for_summary(self):
  limited=self.compare(limit=1);full=self.compare(limit=None);self.assertEqual(len(limited['rows']),1);self.assertEqual(limited['summary']['basis_summaries'],full['summary']['basis_summaries'])
 def test_one_basis_only(self):
  for key,absent in [('net','ourloss'),('ourloss','net')]:
   s=self.compare(selection=key)['summary'];self.assertEqual(list(s['basis_summaries']),[key]);self.assertFalse(any(k.endswith('_'+absent) for k in s['basis_totals']))
 def test_counts_are_per_basis(self):
  s=self.compare(internal=[row(net=100,ourloss=120)],external=[row(outstanding=120)])['summary'];self.assertEqual(s['basis_summaries']['net']['matched_diff'],1);self.assertEqual(s['basis_summaries']['ourloss']['matched_exact'],1)
 def test_many_to_many_sources_count_once(self):
  s=self.compare(internal=[row(net=100,ourloss=200),row(net=50,ourloss=80)],external=[row(outstanding=30),row(outstanding=90)])['summary'];self.assertEqual(s['total_matched'],4);self.assertEqual(s['basis_summaries']['net']['matched_totals']['internal_idr'],150);self.assertEqual(s['basis_summaries']['net']['matched_totals']['cedant_idr'],120);self.assertEqual(s['basis_summaries']['net']['matched_totals']['variance_idr'],30)
 def test_missing_unmatched_amount_does_not_poison_matched_subtotal(self):
  s=self.compare(internal=[row(net=100,ourloss=200),row('B',net=None,ourloss=None)],external=[row(outstanding=120)])['summary'];self.assertIsNone(s['basis_totals']['outstanding_internal_idr_net']);self.assertIsNone(s['basis_totals']['selisih_idr_net']);self.assertEqual(s['basis_summaries']['net']['matched_totals']['variance_idr'],-20)
 def test_missing_matched_amount_or_fx_remains_unknown(self):
  s=self.compare(internal=[row(net=None,ourloss=200)],external=[row(outstanding=120)])['summary'];self.assertIsNone(s['basis_summaries']['net']['matched_totals']['variance_idr']);self.assertIsNone(s['basis_summaries']['net']['matched_totals']['internal_idr'])
  s=self.compare(internal=[row(net=100,ourloss=200,currency='USD',os_rate=None)],external=[row(outstanding=120,currency='USD')])['summary'];self.assertIsNone(s['basis_summaries']['net']['matched_totals']['variance_idr'])
 def test_no_matches_has_zero_matched_subtotals(self):
  s=self.compare(internal=[row('X',net=100,ourloss=200)],external=[row('Y',outstanding=120)])['summary'];self.assertEqual(s['basis_summaries']['net']['matched_totals']['variance_idr'],0);self.assertEqual(s['basis_summaries']['net']['matched_totals']['internal_idr'],0)
 def test_fx_conversion_is_separate_for_each_basis(self):
  s=self.compare(internal=[row(net=2,ourloss=3,currency='USD',os_rate=16000)],external=[row(outstanding=2,currency='USD')])['summary'];self.assertEqual(s['basis_summaries']['net']['matched_totals']['variance_idr'],0);self.assertEqual(s['basis_summaries']['ourloss']['matched_totals']['variance_idr'],16000)
 def test_zero_amount_is_not_missing(self):
  s=self.compare(internal=[row(net=0,ourloss=0)],external=[row(outstanding=0)])['summary'];self.assertEqual(s['basis_totals']['outstanding_internal_idr_net'],0);self.assertEqual(s['basis_summaries']['net']['matched_totals']['variance_idr'],0)
if __name__=='__main__':unittest.main()

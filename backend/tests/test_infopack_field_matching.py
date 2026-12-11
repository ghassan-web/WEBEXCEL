"""Pure matching tests; never import application settings, .env, or database models."""
import importlib, os, sys, types, unittest
from pathlib import Path

services=Path(os.environ.get('INFOPACK_TEST_SERVICES',str(Path(__file__).resolve().parents[1]/'app/services')))
pkg=types.ModuleType('infopack_test_services');pkg.__path__=[str(services)];sys.modules[pkg.__name__]=pkg
engine=importlib.import_module('infopack_test_services.infopack_matching')
reconcile=engine.reconcile_infopack

def internal(**kw):
    return dict({'cedant_code':'LB003','cedant_name':'ABB','year':2025,'month':9,'loss_ref':'CLM001','class_code':'NM11','dol':'2023-01-02','insured':'PT SAMPLE','currency':'IDR','outstanding':95,'refcode':'TRT-A','os_rate':1,'broker':'DIRECT'},**kw)

def external(**kw):
    return dict({'cedant_code':'LB003','cedant_name':'ABB','year':2025,'month':9,'loss_ref':'CLM001','class_code':'NM11','dol':'2023-01-02','insured':'PT SAMPLE','currency':'IDR','surplus_outstanding':1000,'qs_outstanding':2000,'table_name':'webos_claim_infopack_abb'},**kw)

def treaty(**kw):return dict({'code':'TRT-A','share':10,'kind':'Fire Surplus'},**kw)

class InfoPackMatching(unittest.TestCase):
    def run_match(self,rows_i=None,rows_e=None,rows_t=None,pov='infopack_vs_internal',fields=None,**kw):
        return reconcile(rows_i if rows_i is not None else [internal()],rows_e if rows_e is not None else [external()],rows_t if rows_t is not None else [treaty()],fields or ['loss_ref'],pov,**kw)
    def test_can_match_by_cob_or_insured_without_loss_ref(self):
        for fields in (['class_code'], ['insured'], ['class_code', 'insured']):
            with self.subTest(fields=fields):
                result = self.run_match([internal(loss_ref=None)], [external(loss_ref=None)], fields=fields)
                self.assertEqual(result['summary']['total_matched'], 1)

    def test_share_percent_points_and_native_difference(self):
        result=self.run_match();r=result['rows'][0]['base_row']
        self.assertEqual((r['outstanding_infopack'],r['selisih'],r['selisih_idr']),(100,5,5))
        self.assertEqual(r['treaty_share_percent'],10)
    def test_reverse_pov_reverses_sign(self):self.assertEqual(self.run_match(pov='internal_vs_infopack')['summary']['total_variance_idr'],-5)
    def test_one_infopack_many_internal(self):
        result=self.run_match([internal(outstanding=60),internal(outstanding=35)])
        self.assertEqual([r['base_row']['flag_hitung'] for r in result['rows']],[1,0])
        self.assertEqual(result['summary']['total_cedant_outstanding'],100)
        self.assertEqual(result['summary']['total_variance'],5)
    def test_internal_pov_uses_opposite_counter(self):
        result=self.run_match([internal(outstanding=60),internal(outstanding=35)],pov='internal_vs_infopack')
        self.assertEqual([r['base_row']['flag_hitung'] for r in result['rows']],[1,1])
        self.assertEqual(result['summary']['total_variance'],-5)
    def test_many_to_many_totals(self):
        result=self.run_match([internal(outstanding=60),internal(outstanding=35)],[external(surplus_outstanding=400),external(surplus_outstanding=600)])
        self.assertEqual(result['total_rows'],4);self.assertEqual(result['summary']['total_cedant_outstanding'],100)
        self.assertEqual(result['summary']['total_master_outstanding'],95);self.assertEqual(result['summary']['total_variance'],5)
    def test_both_components_have_separate_legs(self):
        result=self.run_match([internal(outstanding=95),internal(outstanding=100,refcode='TRT-Q')],rows_t=[treaty(),treaty(code='TRT-Q',kind='FIRE Q SHARE',share=5)])
        self.assertEqual([r['base_row']['outstanding_infopack'] for r in result['rows']],[100,100])
        self.assertEqual([r['base_row']['flag_hitung'] for r in result['rows']],[1,1])
        self.assertEqual(result['summary']['total_variance'],5)
    def test_component_allocation_across_contracts_held(self):
        result=self.run_match([internal(),internal(refcode='TRT-B')],rows_t=[treaty(),treaty(code='TRT-B',share=20)])
        self.assertTrue(all(r['base_row']['status_perhitungan']=='ALOKASI_TREATY_AMBIGU' for r in result['rows']))
        self.assertIsNone(result['summary']['total_variance'])
    def test_duplicate_treaty_code_not_arbitrarily_selected(self):
        result=self.run_match(rows_t=[treaty(),treaty()]);self.assertEqual(result['rows'][0]['base_row']['status_perhitungan'],'TREATY_AMBIGU')
        self.assertIsNone(result['rows'][0]['base_row']['outstanding_infopack'])
    def test_missing_treaty(self):self.assertEqual(self.run_match(rows_t=[])['rows'][0]['base_row']['status_perhitungan'],'TREATY_TIDAK_DITEMUKAN')
    def test_missing_refcode(self):self.assertEqual(self.run_match([internal(refcode=None)])['rows'][0]['base_row']['status_perhitungan'],'REFCODE_KOSONG')
    def test_missing_share_not_zero(self):
        r=self.run_match(rows_t=[treaty(share=None)])['rows'][0]['base_row'];self.assertEqual(r['status_perhitungan'],'SHARE_BELUM_TERSEDIA');self.assertIsNone(r['selisih'])
    def test_unknown_and_conflicting_kind(self):
        for value in ('PR','QS and SURPLUS','UNKNOWN'):
            self.assertEqual(self.run_match(rows_t=[treaty(kind=value)])['rows'][0]['base_row']['status_perhitungan'],'JENIS_TREATY_BELUM_JELAS')
    def test_xol_not_coerced_to_surplus(self):self.assertEqual(self.run_match(rows_t=[treaty(kind='Property 2nd Layer XL')])['rows'][0]['base_row']['status_perhitungan'],'XOL_BELUM_DIDUKUNG')
    def test_missing_selected_amount_not_fallback_to_other_component(self):
        r=self.run_match(rows_e=[external(surplus_outstanding=None)])['rows'][0]['base_row'];self.assertEqual(r['status_perhitungan'],'NILAI_INFOPACK_BELUM_TERSEDIA');self.assertIsNone(r['outstanding_infopack'])
    def test_invalid_share(self):
        for share in (-1,101):self.assertEqual(self.run_match(rows_t=[treaty(share=share)])['rows'][0]['base_row']['status_perhitungan'],'SHARE_TIDAK_VALID')
    def test_zero_share_and_nominal_valid(self):
        for share,amount in [(0,1000),(10,0)]:
            r=self.run_match(rows_e=[external(surplus_outstanding=amount)],rows_t=[treaty(share=share)])['rows'][0]['base_row'];self.assertEqual(r['outstanding_infopack'],0);self.assertEqual(r['status_perhitungan'],'SIAP_DIHITUNG')
    def test_fraction_not_auto_scaled_to_percent(self):self.assertEqual(self.run_match(rows_t=[treaty(share=0.1)])['rows'][0]['base_row']['outstanding_infopack'],1)
    def test_blank_and_placeholder_refs_never_match(self):
        for value in ('',None,'0','TBA','VARIOUS'):
            r=self.run_match([internal(loss_ref=value)],[external(loss_ref=value)])['rows'][0]['base_row'];self.assertEqual(r['flag_match'],'NOT MATCHING');self.assertIsNone(r['selisih'])
    def test_at_least_one_field_is_required(self):
        with self.assertRaises(ValueError):reconcile([internal()], [external()], [treaty()], [], 'infopack_vs_internal')
    def test_duplicate_and_unknown_fields_rejected(self):
        for fields in (['loss_ref','loss_ref'],['loss_ref','garbage']):
            with self.assertRaises(ValueError):self.run_match(fields=fields)
    def test_scope_and_period_cannot_cross_match(self):
        for changes in ({'year':2024},{'month':8},{'cedant_code':'OTHER'}):
            self.assertEqual(self.run_match([internal(**changes)])['rows'][0]['flag_match'],'NOT MATCHING')
    def test_additional_fields_use_and(self):self.assertEqual(self.run_match([internal(class_code='MR11')],fields=['loss_ref','class_code'])['rows'][0]['flag_match'],'NOT MATCHING')
    def test_date_and_class_alias(self):self.assertEqual(self.run_match([internal(class_code='FIRE',dol='02/01/2023')],fields=['loss_ref','class_code','dol'],class_aliases={'fire':'nm11'})['rows'][0]['flag_match'],'MATCHING')
    def test_fx(self):
        r=self.run_match([internal(currency='USD',os_rate=16000)],[external(currency='USD')])['rows'][0]['base_row'];self.assertEqual(r['selisih_idr'],80000)
    def test_ambiguous_fx_holds_idr_but_not_native(self):
        result=self.run_match([internal(currency='USD',os_rate=16000,outstanding=60),internal(currency='USD',os_rate=17000,outstanding=35)],[external(currency='USD')]);self.assertEqual(result['summary']['total_variance'],5);self.assertIsNone(result['summary']['total_variance_idr'])
    def test_cross_currency_idr_without_native_difference(self):
        result=self.run_match([internal(currency='USD',os_rate=16000,outstanding=0.005)],[external()]);r=result['rows'][0]['base_row'];self.assertIsNone(r['selisih']);self.assertEqual(r['selisih_idr'],20)
    def test_truncation_keeps_global_totals(self):
        result=self.run_match([internal(outstanding=60),internal(outstanding=35)],limit=1);self.assertEqual(len(result['rows']),1);self.assertTrue(result['summary']['truncated']);self.assertEqual(result['summary']['total_variance'],5)
    def test_missing_calculation_blocks_partial_total(self):
        result=self.run_match([internal(),internal(loss_ref='B',refcode='missing')],[external(),external(loss_ref='B')]);self.assertIsNone(result['summary']['total_variance_idr'])
    def test_pair_guard(self):
        with self.assertRaises(ValueError):self.run_match([internal(),internal()],[external(),external()],max_pairs=3)
    def test_empty_inputs(self):self.assertEqual(self.run_match([],[])['total_rows'],0)
    def test_template_columns(self):
        cols=self.run_match()['base_columns'];self.assertEqual(len(cols),34);self.assertIn('treaty_share_percent',cols);self.assertIn('qs_infopack',cols)

if __name__=='__main__':unittest.main()

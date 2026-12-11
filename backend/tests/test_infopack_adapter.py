import os,sys,types,importlib,unittest
from pathlib import Path
from unittest.mock import patch
services=Path(os.environ.get('INFOPACK_TEST_SERVICES',str(Path(__file__).resolve().parents[1]/'app/services')))
pkg=types.ModuleType('infopack_adapter_tests');pkg.__path__=[str(services)];sys.modules[pkg.__name__]=pkg
m=importlib.import_module('infopack_adapter_tests.infopack_matching_db')
class AdapterTests(unittest.TestCase):
 def test_defaults(self):
  with patch.dict(os.environ,{},clear=True): self.assertEqual(m.configuration(), dict(schema='clickhouse',table='treaty',code='trt_code',share='trt_snd_shr'))
 def test_bad_identifier(self):
  with patch.dict(os.environ,{'FSI_TREATY_TABLE':'treaty; DROP TABLE x'},clear=True):
   with self.assertRaises(m.HTTPException):m.configuration()
 def test_basis_columns_come_from_oscln(self):
  cols=[{'name':x} for x in ['OurLoss','NET','refcode']]
  plan=m.internal_plan(cols)
  self.assertEqual((plan['ourloss'],plan['net']),('OurLoss','NET'))
  self.assertNotIn('outstanding',plan)
  m.require_basis_columns('both',plan)
  with self.assertRaises(m.HTTPException):m.require_basis_columns('both',m.internal_plan(cols[1:]))
 def test_resolves_mapped_insured_header_in_selected_table(self):
  columns = {'DocNo', 'Name_TTG', 'CustomerName'}
  self.assertEqual(m.resolve_insured_column(columns, ['Old Insured Header', 'name_ttg']), 'Name_TTG')
  self.assertEqual(m.resolve_insured_column(columns, ['CustomerName']), 'CustomerName')
  self.assertIsNone(m.resolve_insured_column({'DocNo', 'Sum Insured'}, ['Missing Insured Header']))
 def test_insured_matches_a_sanitized_mapped_header(self):
  self.assertEqual(m.resolve_insured_column({'policy_no_insured'}, ['Policy No / Insured']), 'policy_no_insured')
 def test_insured_recognizes_explicit_headers_without_mapping_history(self):
  self.assertEqual(m.resolve_insured_column({'Name TTG', 'Sum Insured'}), 'Name TTG')
  self.assertIsNone(m.resolve_insured_column({'Sum Insured', 'Loss Ref'}))
 def test_infopack_recognizes_bhayangkara_compound_header(self):
  columns = ['Policy No. / Insured', 'PLA / No']
  self.assertEqual(m.resolve_infopack_insured_column(columns, ['Insured Name']), 'Policy No. / Insured')
  self.assertIsNone(m.resolve_infopack_insured_column(['Policy No.', 'Sum Insured'], []))
  self.assertIsNone(m.internal_plan([{'name': 'Policy No. / Insured'}])['insured'])
 def test_insured_prefers_mapping_over_default_alias(self):
  self.assertEqual(m.resolve_insured_column({'Name_TTG', 'insured'}, ['Name_TTG']), 'Name_TTG')
 def test_internal_insured_alias_preserves_physical_name(self):
  cols = [{'name': 'Name_TTG'}, {'name': 'net'}]
  self.assertEqual(m.internal_plan(cols)['insured'], 'Name_TTG')
 def test_kind_schema(self):
  prep=types.SimpleNamespace(quote=lambda s:'"'+s+'"',quote_schema=lambda s:'"'+s+'"')
  db=types.SimpleNamespace(get_bind=lambda:types.SimpleNamespace(dialect=types.SimpleNamespace(identifier_preparer=prep)))
  cols=lambda *args:[{'name':x} for x in ['trt_code','trt_snd_shr','trt_name']]
  cfg=dict(schema='clickhouse',table='treaty',code='trt_code',share='trt_snd_shr')
  self.assertEqual(m.treaty_plan(db,cols,cfg)['kind'],['trt_name'])
 def test_missing_share(self):
  with self.assertRaises(m.HTTPException):m.treaty_plan(None,lambda *a:[{'name':'trt_code'}],dict(schema='clickhouse',table='treaty',code='trt_code',share='trt_snd_shr'))
 def test_rejects_invalid_fields_before_db(self):
  for fields in [[],['dol','dol'],['wrong'],[{}]]:
   with self.subTest(fields=fields):
    with self.assertRaises(m.HTTPException):m.run_infopack_preview(None,None,{'match_fields':fields},result_schema='public',webos_table=None,list_columns=None,fsi_schema='clickhouse',fsi_table='oscln',limit=10)
if __name__=='__main__':unittest.main()

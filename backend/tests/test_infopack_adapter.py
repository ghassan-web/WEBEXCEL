import os,sys,types,importlib,unittest
from pathlib import Path
from unittest.mock import patch
services=Path(os.environ.get('INFOPACK_TEST_SERVICES',str(Path(__file__).resolve().parents[1]/'app/services')))
pkg=types.ModuleType('infopack_adapter_tests');pkg.__path__=[str(services)];sys.modules[pkg.__name__]=pkg
m=importlib.import_module('infopack_adapter_tests.infopack_matching_db')
class AdapterTests(unittest.TestCase):
 def test_defaults(self):
  with patch.dict(os.environ,{},clear=True): self.assertEqual(m.configuration()['outstanding'],'ourloss')
 def test_bad_identifier(self):
  with patch.dict(os.environ,{'FSI_TREATY_TABLE':'treaty; DROP TABLE x'},clear=True):
   with self.assertRaises(m.HTTPException):m.configuration()
 def test_basis_override(self):
  cols=[{'name':x} for x in ['ourloss','net','refcode']]
  self.assertEqual(m.internal_plan(cols,{'outstanding':'ourloss'})['outstanding'],'ourloss')
  self.assertEqual(m.internal_plan(cols,{'outstanding':'net'})['outstanding'],'net')
 def test_kind_schema(self):
  prep=types.SimpleNamespace(quote=lambda s:'"'+s+'"',quote_schema=lambda s:'"'+s+'"')
  db=types.SimpleNamespace(get_bind=lambda:types.SimpleNamespace(dialect=types.SimpleNamespace(identifier_preparer=prep)))
  cols=lambda *args:[{'name':x} for x in ['trt_code','trt_snd_shr','trt_name']]
  cfg=dict(schema='clickhouse',table='treaty',code='trt_code',share='trt_snd_shr',kind='')
  self.assertEqual(m.treaty_plan(db,cols,cfg)['kind'],['trt_name'])
  with self.assertRaises(m.HTTPException):m.treaty_plan(db,cols,{**cfg,'kind':'wrong'})
 def test_missing_share(self):
  with self.assertRaises(m.HTTPException):m.treaty_plan(None,lambda *a:[{'name':'trt_code'}],dict(schema='clickhouse',table='treaty',code='trt_code',share='trt_snd_shr',kind=''))
 def test_requires_loss_ref_before_db(self):
  for fields in [[],['dol'],['loss_ref','loss_ref'],['loss_ref','wrong']]:
   with self.subTest(fields=fields):
    with self.assertRaises(m.HTTPException):m.run_infopack_preview(None,None,{'match_fields':fields},result_schema='public',webos_table=None,list_columns=None,fsi_schema='clickhouse',fsi_table='oscln',limit=10)
if __name__=='__main__':unittest.main()

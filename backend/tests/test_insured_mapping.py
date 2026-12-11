import ast,unittest
from pathlib import Path
root=Path(__file__).resolve().parent
p=root/'master.py'
if not p.exists():p=root.parent/'app/routers/master.py'
tree=ast.parse(p.read_text(encoding='utf-8'));fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_mapped_insured_value')
namespace={};exec(compile(ast.Module(body=[fn],type_ignores=[]),str(p),'exec'),namespace);read=namespace['_mapped_insured_value']
class InsuredMappingTests(unittest.TestCase):
 def test_no_mapping_never_uses_policy_or_loss_ref(self):
  self.assertIsNone(read({'Policy No':'POL001','Loss Ref':'CLM001','insured':'RAW NAME'},{'loss_ref':'Loss Ref','policy_number':'Policy No'}))
 def test_blank_mapped_cell_stays_blank(self):
  for value in [None,'']:
   with self.subTest(value=value):self.assertEqual(read({'Insured':value,'Policy No':'POL001'},{'insured':'Insured','loss_ref':'Policy No'}),value)
 def test_missing_mapped_column_stays_empty(self):self.assertIsNone(read({'Policy No':'POL001'},{'insured':'Insured'}))
 def test_exact_mapping_has_priority(self):self.assertEqual(read({'Insured':'PT A','Policy No':'POL001'},{'insured':'Insured','loss_ref':'Policy No'}),'PT A')
 def test_legacy_title_mapping(self):self.assertEqual(read({'NAME':'PT A'},{'title':'NAME'}),'PT A')
 def test_no_value_type_guessing(self):self.assertEqual(read({'NAME':0},{'insured':'NAME'}),0)
if __name__=='__main__':unittest.main()

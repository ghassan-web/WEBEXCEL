import importlib.util,unittest
from pathlib import Path
from sqlalchemy import text
from sqlalchemy.dialects.postgresql.psycopg2 import PGDialect_psycopg2
p=Path(__file__).resolve().parent/'sql_identifiers.py'
if not p.exists():p=Path(__file__).resolve().parents[1]/'app/services/sql_identifiers.py'
spec=importlib.util.spec_from_file_location('identifier_fix',p);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class IdentifierTests(unittest.TestCase):
 def test_driver_roundtrip(self):
  dialect=PGDialect_psycopg2();prep=m.text_identifier_preparer()
  for name in ['Quota Share (100%)','Gross 100%','literal%%','quote"name','field:rate','normal','nilai_日本%']:
   with self.subTest(name=name):
    quoted=prep.quote(name)
    sql=str(text('SELECT '+quoted+' FROM '+prep.quote_schema('public')+'.'+prep.quote('test')).compile(dialect=dialect))
    sent=sql % {}
    self.assertEqual(sent,'SELECT "'+name.replace('"','""')+'" FROM "public"."test"')
 def test_injection_is_identifier(self):
  self.assertEqual(m.text_identifier_preparer().quote('a"; DROP TABLE t;--'),'"a""; DROP TABLE t;--"')
 def test_invalid_identifier(self):
  for name in [None,'bad\x00name']:
   with self.assertRaises(ValueError):m.text_identifier_preparer().quote(name)
if __name__=='__main__':unittest.main()

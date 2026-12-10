from io import BytesIO
from unittest.mock import patch
import unittest
from openpyxl import Workbook
from app.services import excel_service as service

class HeaderTests(unittest.TestCase):
    def fixture(self):
        wb=Workbook();ws=wb.active;ws.title='Claims'
        ws.append(['COMPANY','ABB'])
        for c,value in enumerate(['PLA','INSURED','D.O.L','Gross','Distribution of Loss(es)',None],1):ws.cell(10,c,value)
        for c in (1,2,3):ws.merge_cells(start_row=10,start_column=c,end_row=13,end_column=c)
        ws.merge_cells('E10:F10');ws.merge_cells('E11:F11');ws['E11']='Proportional Treaty'
        ws['D11']='Incurred';ws['E13']='QS';ws['F13']='SPL'
        ws.append(['00123','PT EXAMPLE','12 Oktober 2023',500,100,400])
        ws.append(['00456','PT NEXT','14 Juli 2021',600,200,400])
        data=BytesIO();wb.save(data);wb.close();return data.getvalue()
    def test_merged_parent_and_blank_middle_row(self):
        parsed=service.ingest_excel_raw(self.fixture(),'Claims',infopack_headers=True)
        self.assertEqual((parsed['header_start_row'],parsed['header_end_row']),(10,13))
        self.assertEqual(parsed['columns'][4:],["Distribution of Loss(es) / Proportional Treaty / QS","Distribution of Loss(es) / Proportional Treaty / SPL"])
        self.assertEqual(parsed['rows'][0]['excel_row'],14)
        self.assertEqual(parsed['rows'][0]['data']['PLA'],'00123')
        self.assertEqual(parsed['columns'][0],'PLA')
    def test_override_removes_subheaders_from_data(self):
        short=service.ingest_excel_raw(self.fixture(),'Claims',infopack_headers=True,header_start_row=10,header_end_row=11)
        fixed=service.ingest_excel_raw(self.fixture(),'Claims',infopack_headers=True,header_start_row=10,header_end_row=13)
        self.assertEqual(short['rows'][0]['excel_row'],13)
        self.assertEqual(fixed['rows'][0]['excel_row'],14)
        self.assertEqual(fixed['total_rows'],2)
    def test_unknown_populated_header_is_explicit_and_requires_review(self):
        wb=Workbook();ws=wb.active;ws.append(['PLA','INSURED','DOL',None]);ws.append(['001','PT A','2025-01-01',100]);data=BytesIO();wb.save(data)
        parsed=service.ingest_excel_raw(data.getvalue(),infopack_headers=True)
        self.assertEqual(parsed['columns'][3],'[Tanpa header — D]')
        self.assertTrue(parsed['header_preview']['needs_review'])
    def test_no_horizontal_fill_outside_merge(self):
        import pandas as pd
        from app.services import infopack_headers as parser
        parsed=parser.parse_frame(pd.DataFrame([['PLA','INSURED','Gross',None],['001','PT A',100,200]]),[],lambda _:0,1,1)
        self.assertEqual(parsed['columns'][3],'[Tanpa header — D]')
    def test_invalid_bounds_rejected(self):
        for a,b in [(0,13),(13,10),(10,999),(10,None)]:
            with self.subTest(a=a,b=b),self.assertRaises(ValueError):service.ingest_excel_raw(self.fixture(),'Claims',infopack_headers=True,header_start_row=a,header_end_row=b)
    def test_shared_ingestion_and_inspection_agree(self):
        data=self.fixture();info=service.inspect_excel_workbook(data,infopack_headers=True)
        parsed=dict(service.iter_ingest_excel_raw_sheets(data,['Claims'],infopack_headers=True))['Claims']
        self.assertEqual(info['sheet_columns']['Claims'],parsed['columns'])
        self.assertEqual(info['sheet_previews']['Claims']['header_end_row'],parsed['header_end_row'])
    def test_list_only_skips_new_parser(self):
        with patch.object(service,'read_infopack_sheet',side_effect=AssertionError('No content scan')):
            info=service.inspect_excel_workbook(self.fixture(),infopack_headers=True,list_only=True)
        self.assertEqual(info['available_sheets'],['Claims'])
    def test_selected_sheet_only(self):
        with patch.object(service,'read_infopack_sheet',wraps=service.read_infopack_sheet) as read:
            service.inspect_excel_workbook(self.fixture(),infopack_headers=True,sheet_names=['Claims'])
        self.assertEqual([call.args[1] for call in read.call_args_list],['Claims'])


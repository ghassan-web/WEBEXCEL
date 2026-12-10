"""Upload currencies observed in the supplied OSCLN snapshot; source codes retained."""
from fastapi import HTTPException

CURRENCY_CODES = frozenset('IDR USD MYR SGD GBP EUR JPY INR DZD KRW PHP AUD ZWD0 HKD DEM CNY AED FJD KES BND BDT KPW NLG TWD THB KWD CHF PKR QAR BEF VND LKR ISK ESP ITL IRR SAR HTG FIM XOF'.split())

def validate_upload_currency(value):
    if not isinstance(value,str) or value.strip().upper() not in CURRENCY_CODES:
        raise HTTPException(status_code=422,detail='Pilih kode mata uang yang tersedia pada daftar currency OSCLN.')
    return value.strip().upper()

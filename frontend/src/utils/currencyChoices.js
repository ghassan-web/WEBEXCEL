// Distinct source codes observed in oscln_202610051342.csv (2,709,900 rows).
// Source-specific and historical codes are retained verbatim; no FX conversion.
export const CURRENCY_CHOICES = [
 ['IDR','Rupiah Indonesia'],['USD','Dolar AS'],['MYR','Ringgit Malaysia'],['SGD','Dolar Singapura'],
 ['GBP','Pound sterling'],['EUR','Euro'],['JPY','Yen Jepang'],['INR','Rupee India'],
 ['DZD','Dinar Aljazair'],['KRW','Won Korea Selatan'],['PHP','Peso Filipina'],['AUD','Dolar Australia'],
 ['ZWD0','Kode sumber OSCLN'],['HKD','Dolar Hong Kong'],['DEM','Deutsche Mark · historis'],['CNY','Yuan Tiongkok'],
 ['AED','Dirham UEA'],['FJD','Dolar Fiji'],['KES','Shilling Kenya'],['BND','Dolar Brunei'],
 ['BDT','Taka Bangladesh'],['KPW','Won Korea Utara'],['NLG','Gulden Belanda · historis'],['TWD','Dolar Taiwan'],
 ['THB','Baht Thailand'],['KWD','Dinar Kuwait'],['CHF','Franc Swiss'],['PKR','Rupee Pakistan'],
 ['QAR','Riyal Qatar'],['BEF','Franc Belgia · historis'],['VND','Dong Vietnam'],['LKR','Rupee Sri Lanka'],
 ['ISK','Krona Islandia'],['ESP','Peseta Spanyol · historis'],['ITL','Lira Italia · historis'],['IRR','Rial Iran'],
 ['SAR','Riyal Saudi'],['HTG','Gourde Haiti'],['FIM','Markka Finlandia · historis'],['XOF','Franc CFA Afrika Barat'],
].map(([class_code,class_name])=>({class_code,class_name}));

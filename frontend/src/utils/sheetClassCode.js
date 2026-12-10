export const CLASS_VALUE_PREFIX = '__sheet_class__:';
export function fixedClassCode(value) {
  return typeof value === 'string' && value.startsWith(CLASS_VALUE_PREFIX) ? value.slice(CLASS_VALUE_PREFIX.length) : '';
}
export function classCodeValue(code) { return code ? CLASS_VALUE_PREFIX + code : ''; }
export const CURRENCY_VALUE_PREFIX = '__sheet_currency__:';
export function fixedCurrency(value) { return typeof value === 'string' && value.startsWith(CURRENCY_VALUE_PREFIX) ? value.slice(CURRENCY_VALUE_PREFIX.length) : ''; }
export function currencyValue(code) { return code ? CURRENCY_VALUE_PREFIX + code : ''; }
export function sheetFixedValues(mapping) { return { ...(fixedClassCode(mapping?.class_code)?{class_code:mapping.class_code}:{}), ...(fixedCurrency(mapping?.currency)?{currency:mapping.currency}:{}) }; }
export function hasSheetFixedValues(mapping) { return Object.keys(sheetFixedValues(mapping)).length > 0; }
export function mappingConfirmationPayload(mapping) {
  const clean = { ...(mapping || {}) };
  const code = fixedClassCode(clean.class_code || clean.cob);
  if (code) { delete clean.class_code; delete clean.cob; }
  const currency = fixedCurrency(clean.currency);
  if (currency) delete clean.currency;
  return { mapping:clean, ...(code ? {class_code_constant:code} : {}), ...(currency ? {currency_constant:currency} : {}) };
}

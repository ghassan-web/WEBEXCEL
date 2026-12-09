export const REVIEW_LABELS = {
  pending: "Belum dikonfirmasi",
  confirmed: "Siap diproses",
  deferred: "Tinjau nanti",
  skipped: "Tidak dipakai",
};

export function reviewSignature(mapping, headers, bounds) {
  return JSON.stringify([Object.entries(mapping || {}).sort(([a], [b]) => a.localeCompare(b)), headers || [], bounds || null]);
}

export function updateSheetDraft(reviews, name, mapping, headers, bounds) {
  const signature = reviewSignature(mapping, headers, bounds);
  if (reviews[name]?.signature === signature) return reviews;
  return { ...reviews, [name]: { mapping: { ...mapping }, signature, status: "pending" } };
}

export function allSelectedReviewed(names, reviews) {
  return names.length > 0 && names.every((name) => ["confirmed", "deferred", "skipped"].includes(reviews[name]?.status));
}

export function selectedConfirmations(sheets, reviews) {
  return sheets.filter((sheet) => reviews[sheet.sheet_name]?.status === "confirmed" && !["ready", "skipped", "empty"].includes(sheet.status));
}

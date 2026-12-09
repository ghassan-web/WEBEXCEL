import test from "node:test";
import assert from "node:assert/strict";
import { updateSheetDraft, reviewSignature, allSelectedReviewed, selectedConfirmations } from "../src/utils/selectedSheetReview.js";

test("every selected sheet needs an explicit decision", () => {
  assert.equal(allSelectedReviewed(["Own retention", "Big loss"], { "Own retention": { status: "confirmed" } }), false);
  assert.equal(allSelectedReviewed(["Own retention", "Big loss"], { "Own retention": { status: "confirmed" }, "Big loss": { status: "deferred" } }), true);
  assert.equal(allSelectedReviewed([], {}), false);
});

test("switching sheets preserves each draft and previous confirmation", () => {
  let reviews = updateSheetDraft({}, "A", { loss_ref: "PLA" }, ["PLA"], null);
  reviews.A.status = "confirmed";
  reviews = updateSheetDraft(reviews, "B", { loss_ref: "Claim No" }, ["Claim No"], null);
  assert.equal(reviews.A.status, "confirmed");
  assert.deepEqual(reviews.A.mapping, { loss_ref: "PLA" });
  assert.deepEqual(reviews.B.mapping, { loss_ref: "Claim No" });
});

test("mapping, header, or boundary changes invalidate confirmation", () => {
  const mapping = { loss_ref: "PLA" };
  let original = updateSheetDraft({}, "A", mapping, ["PLA"], { first: 10, last: 13 });
  original.A.status = "confirmed";
  for (const [nextMap, headers, bounds] of [[{}, ["PLA"], { first: 10, last: 13 }], [mapping, ["CLAIM NO"], { first: 10, last: 13 }], [mapping, ["PLA"], { first: 10, last: 14 }]]) {
    assert.equal(updateSheetDraft(original, "A", nextMap, headers, bounds).A.status, "pending");
  }
  assert.deepEqual(updateSheetDraft(original, "A", {}, ["PLA"], { first: 10, last: 13 }).A.mapping, {});
});

test("only confirmed sheets are sent to processing", () => {
  const sheets = ["A", "B", "C", "D"].map((sheet_name, index) => ({ sheet_name, table_id: index, status: "needs_review", mapping_complete: true }));
  const reviews = { A: { status: "confirmed" }, B: { status: "deferred" }, C: { status: "skipped" } };
  assert.deepEqual(selectedConfirmations(sheets, reviews).map((sheet) => sheet.sheet_name), ["A"]);
  assert.deepEqual(selectedConfirmations([{ ...sheets[0], status: "ready" }], reviews), []);
});

test("equivalent mapping order preserves confirmation", () => {
  const first = { loss_ref: "PLA", dol: "DOL" };
  const second = { dol: "DOL", loss_ref: "PLA" };
  assert.equal(reviewSignature(first, ["PLA", "DOL"], null), reviewSignature(second, ["PLA", "DOL"], null));
});

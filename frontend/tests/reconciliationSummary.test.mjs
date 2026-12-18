import test from 'node:test';
import assert from 'node:assert/strict';
import {summaryModel} from '../src/utils/reconciliationSummary.js';

function summary(basis='both',pov='internal_vs_cedant') {
  return {internal_basis:basis,primary_basis:basis==='both'?'net':basis,pov,total_cedant_outstanding_idr:120,
    basis_totals:{outstanding_internal_idr_net:650,outstanding_internal_idr_ourloss:880,selisih_idr_net:530,selisih_idr_ourloss:760},
    basis_summaries:{net:{matched_diff:2,matched_totals:{internal_idr:150,cedant_idr:120,variance_idr:30}},ourloss:{matched_exact:1,matched_totals:{internal_idr:280,cedant_idr:120,variance_idr:160}}}};
}
test('both shows independent Net/Our Loss and a dedicated cedant card',()=>{
  const model=summaryModel(summary());
  assert.deepEqual(model.amountCards.map(c=>c.value),[650,880,120]);
  assert.deepEqual(model.varianceCards.map(c=>c.value),[530,760]);
  assert.deepEqual(model.matchedCards.map(c=>c.value),[30,160]);
  assert.match(model.amountCards[0].label,/Seluruh cakupan/);
  assert.match(model.amountCards[2].label,/OS Cedant — Matched/);
});
test('single basis does not display any cards for the other basis',()=>{
  for(const [selection,absent] of [['net','OURLOSS'],['ourloss','NET']]) {
    const model=summaryModel(summary(selection));
    const cards=[...model.amountCards,...model.varianceCards,...model.matchedCards];
    assert.ok(cards.every(c=>!c.label.includes(absent)));
    assert.equal(model.amountCards.length,2);assert.equal(model.varianceCards.length,1);assert.equal(model.matchedCards.length,1);
  }
});
test('external POV swaps full vs matched scope and subtraction direction',()=>{
  const model=summaryModel(summary('both','cedant_vs_internal'));
  assert.match(model.amountCards[0].label,/Matched/);assert.match(model.amountCards[2].label,/Seluruh cakupan/);
  assert.equal(model.direction,'OS Cedant − Internal');
});
test('unknown values stay unknown and zero stays zero',()=>{
  const s=summary('net');s.basis_totals.outstanding_internal_idr_net=null;s.basis_totals.selisih_idr_net=0;
  const model=summaryModel(s);assert.equal(model.amountCards[0].value,null);assert.equal(model.varianceCards[0].value,0);
});
test('missing second basis never reuses the primary amount',()=>{
  const s=summary();delete s.basis_totals.outstanding_internal_idr_ourloss;
  const model=summaryModel(s);assert.equal(model.amountCards[1].value,null);
});
test('InfoPack uses the RIU label without inventing matched-only metrics',()=>{
  const s=summary('ourloss','infopack_vs_internal');delete s.basis_summaries;
  const model=summaryModel(s);assert.match(model.amountCards.at(-1).label,/InfoPack bagian RIU/);assert.equal(model.matchedCards.length,0);
});

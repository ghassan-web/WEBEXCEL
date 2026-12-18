export function summaryModel(summary) {
  const selection=summary.internal_basis || summary.primary_basis || 'net';
  const bases=selection==='both'?['net','ourloss']:[selection==='ourloss'?'ourloss':'net'];
  const internalPOV=String(summary.pov||'').startsWith('internal_vs_');
  const info=String(summary.pov||'').includes('infopack');
  const counterpart=info?'InfoPack bagian RIU':'OS Cedant';
  const labels={net:'NET',ourloss:'OURLOSS'};
  const totals=summary.basis_totals || {};
  const perBasis=key=>summary.basis_summaries?.[key] || {};
  const measure=(key,field,legacy)=>Object.hasOwn(totals,`${field}_${key}`)?totals[`${field}_${key}`]:(key===(summary.primary_basis || bases[0])?summary[legacy]:null);
  const amountCards=bases.map(key=>({id:`internal-${key}`,label:`Total ${labels[key]} Internal — ${internalPOV?'Seluruh cakupan':'Matched'}`,value:measure(key,'outstanding_internal_idr','total_master_outstanding_idr'),hint:internalPOV?'Termasuk baris internal tanpa pasangan; sesuai cedant dan periode perbandingan.':'Hanya baris internal yang memiliki pasangan; dihitung sekali per baris sumber.'}));
  amountCards.push({id:'counterpart',label:`Outstanding ${counterpart} — ${internalPOV?'Matched':'Seluruh cakupan'}`,value:summary.total_cedant_outstanding_idr,hint:internalPOV?'Hanya sisi pembanding yang memiliki pasangan; tanpa penghitungan berulang.':'Seluruh baris sisi POV dalam cakupan perbandingan.'});
  const direction=internalPOV?`Internal − ${counterpart}`:`${counterpart} − Internal`;
  const varianceCards=bases.map(key=>({id:`variance-${key}`,label:`Selisih ${labels[key]} — Seluruh hasil POV`,value:measure(key,'selisih_idr','total_variance_idr'),hint:`${direction}. Termasuk baris POV tanpa pasangan.`}));
  const matchedCards=bases.filter(key=>perBasis(key).matched_totals || (bases.length===1&&summary.matched_totals)).map(key=>{
    const outcome=perBasis(key);
    const matched=outcome.matched_totals || summary.matched_totals;
    return {id:`matched-${key}`,label:`Selisih ${labels[key]} — Matched`,value:matched.variance_idr,internal:matched.internal_idr,counterpart:matched.cedant_idr,direction,exact:outcome.matched_exact??summary.matched_exact,different:outcome.matched_diff??summary.matched_diff,unvalued:outcome.matched_unvalued??summary.matched_unvalued};
  });
  return {bases,internalPOV,counterpart,direction,amountCards,varianceCards,matchedCards};
}

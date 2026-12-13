import { useEffect, useState } from 'react';
import { getCorrectionClasses } from '../services/api';
import { CURRENCY_CHOICES } from '../utils/currencyChoices';
import { fixedCurrency, currencyValue, fixedClassCode, classCodeValue } from '../utils/sheetClassCode';

let catalogRequest;
function loadClasses() { if (!catalogRequest) catalogRequest=getCorrectionClasses().catch(e=>{catalogRequest=null;throw e;}); return catalogRequest; }
export default function ClassCodeSource({value='', onChange, options=[], disabled=false, sheetName='', kind='class'}) {
 const isCurrency=kind==='currency';
 const readValue=isCurrency?fixedCurrency:fixedClassCode;
 const makeValue=isCurrency?currencyValue:classCodeValue;
 const fieldLabel=isCurrency?'Currency':'Class Code';
 const noun=isCurrency?'mata uang':'kelas';
 const searchLabel=isCurrency?'Cari kode atau nama mata uang':'Cari kode atau nama kelas';
 const selected=readValue(value);
 const [mode,setMode]=useState(selected?'manual':'column');
 const [query,setQuery]=useState('');
 const [open,setOpen]=useState(false);
 const [classes,setClasses]=useState([]);
 const [error,setError]=useState('');
 useEffect(()=>{if(isCurrency){setClasses(CURRENCY_CHOICES);return;}loadClasses().then(r=>setClasses(r.classes||[])).catch(e=>setError(e.message));},[isCurrency]);
 useEffect(()=>{if(selected)setMode('manual');else if(value)setMode('column');},[value,selected]);
 const selectedClass=classes.find(c=>c.class_code===selected);
 const visible=classes.filter(c=>`${c.class_code} ${c.class_name}`.toLowerCase().includes(query.trim().toLowerCase()));
 const control='w-full rounded-[var(--radius-control)] border border-[var(--color-line)] bg-[var(--color-surface)] px-2.5 py-2 text-xs text-[var(--color-ink)]';
 function chooseMode(next){setMode(next);setOpen(next==='manual');setQuery('');onChange('');}
 return <div className="space-y-2 min-w-[210px]">
  <div className="flex flex-wrap gap-1">{[['column','Kolom Excel'],['manual',isCurrency?'Pilih mata uang':'Pilih kode kelas']].map(([key,label])=><button key={key} type="button" disabled={disabled} aria-pressed={mode===key} onClick={()=>chooseMode(key)} className={`rounded border px-2 py-1 text-xs disabled:opacity-50 ${mode===key?'border-[var(--color-brand)] bg-[var(--color-brand)] text-white':'border-[var(--color-line)] bg-[var(--color-surface)] text-[var(--color-ink-muted)]'}`}>{label}</button>)}</div>
  {mode==='column'?<select aria-label={`Kolom Excel untuk ${fieldLabel}`} disabled={disabled} className={control} value={selected?'':value} onChange={e=>onChange(e.target.value)}><option value="">— Pilih kolom Excel —</option>{options.map(o=><option key={o.value} value={o.value} disabled={o.disabled}>{o.label}</option>)}</select>:<>
    <input aria-label={searchLabel} type="search" className={control} disabled={disabled} value={query} onFocus={()=>setOpen(true)} onChange={e=>{setQuery(e.target.value);setOpen(true);}} placeholder={selected?`${selected} · ${selectedClass?.class_name||''}`:`${searchLabel}…`} onKeyDown={e=>{if(e.key==='Escape')setOpen(false);if(e.key==='Enter'&&visible.length===1){e.preventDefault();onChange(makeValue(visible[0].class_code));setOpen(false);setQuery('');}}}/>
    {open&&<div className="max-h-52 overflow-y-auto rounded border border-[var(--color-line)] bg-[var(--color-surface)]"><p className="px-3 py-1.5 text-[11px] text-[var(--color-ink-muted)]">{visible.length} dari {classes.length} {noun}</p>{visible.map(c=><button key={c.class_code} type="button" disabled={disabled} className="flex w-full gap-3 px-3 py-2 text-left text-xs hover:bg-[var(--color-brand-soft)]" onClick={()=>{onChange(makeValue(c.class_code));setOpen(false);setQuery('');}}><span className="font-mono text-[var(--color-brand)]">{c.class_code}</span><span>{c.class_name}</span></button>)}{!visible.length&&<p className="p-3 text-xs text-[var(--color-ink-muted)]">Kode atau nama {noun} tidak ditemukan.</p>}</div>}
    {error&&<p role="alert" className="text-xs text-[var(--color-danger)]">{error}</p>}
    <p className="text-[11px] text-[var(--color-ink-muted)]">{selected?`${selected} · ${selectedClass?.class_name||''} digunakan untuk semua baris isi terpilih`:'Pilih satu kode untuk seluruh baris isi terpilih'}{sheetName?` pada sheet ${sheetName}.`:'.'}</p>
   </>}
 </div>;
}

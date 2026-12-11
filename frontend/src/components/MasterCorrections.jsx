import SearchableCodeSelect from "./SearchableCodeSelect";
import { useEffect, useState } from 'react';
import { masterCorrection, getCorrectionClasses } from '../services/api';

const control='mt-1 w-full rounded border border-[var(--color-line)] bg-[var(--color-surface)] p-2 text-sm text-[var(--color-ink)]';
export default function MasterCorrections({dataset, cedant, options, row, onClose, onSaved}) {
  const [field,setField]=useState(row?.field || 'class_code');
  const [code,setCode]=useState(row?.cedant || cedant || '');
  const [month,setMonth]=useState(row?.bulan || '');
  const [year,setYear]=useState(row?.tahun || '');
  const [find,setFind]=useState(row?.value || '');
  const [replacement,setReplacement]=useState('');
  const [classes,setClasses]=useState([]);
  const [preview,setPreview]=useState(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');
  useEffect(()=>{getCorrectionClasses().then(r=>setClasses(r.classes || [])).catch(e=>setError(e.message));},[]);
  const payload={dataset,cedant_code:code,month,year,field,find,replacement,...(row?{row_id:row.id}:{})};
  function change(setter,value){setter(value);setPreview(null);setError('');}
  async function run(apply){setBusy(true);setError('');try{const result=await masterCorrection({...payload,...(apply?{token:preview.token}:{})},apply);if(apply){onSaved(result.count);onClose();}else setPreview(result);}catch(e){setError(e.message);setPreview(null);}finally{setBusy(false);}}
  return <section aria-label="Koreksi data" className="border border-[var(--color-line)] rounded-[var(--radius-surface)] bg-[var(--color-surface)] p-5 space-y-4">
    <div><h3 className="font-semibold">{row?'Edit satu baris':'Cari & Ganti'}</h3><p className="text-xs text-[var(--color-ink-muted)]">{dataset} · {row?row.id:'Cocok persis. Semua baris pada cedant dan periode ini, termasuk halaman lain.'}</p></div>
    <fieldset disabled={busy} className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
      <label>Cedant<select className={control} value={code} disabled={!!row} onChange={e=>change(setCode,e.target.value)}><option value="">Pilih cedant</option>{options.map(o=><option key={o.code} value={o.code}>{o.code} · {o.name}</option>)}{row&&!options.some(o=>o.code===code)&&<option value={code}>{code}</option>}</select></label>
      <label>Bulan<input className={control} type="number" min="1" max="12" value={month} readOnly={!!row} onChange={e=>change(setMonth,e.target.value)}/></label>
      <label>Tahun<input className={control} type="number" min="1900" max="9999" value={year} readOnly={!!row} onChange={e=>change(setYear,e.target.value)}/></label>
      <label>Kolom<select className={control} value={field} disabled={!!row} onChange={e=>{change(setField,e.target.value);setFind('');setReplacement('');}}><option value="class_code">Class Code</option><option value="dol">DOL</option></select></label>
      <label>Nilai saat ini<input className={control} type={field==='dol'?'date':'text'} value={find} readOnly={!!row} placeholder="Kosong = nilai NULL/kosong" onChange={e=>change(setFind,e.target.value)}/></label>
      <div>
        <label htmlFor="master-correction-replacement">Ganti menjadi</label>
        {field === 'class_code' ? (
          <div className="mt-1">
            <SearchableCodeSelect
              id="master-correction-replacement"
              options={classes.map((item) => ({ code: item.class_code, name: item.class_name }))}
              value={replacement}
              onChange={(value) => change(setReplacement, value)}
              disabled={busy}
              placeholder="Cari kode atau nama kelas"
              clearLabel="Kosongkan pilihan"
            />
          </div>
        ) : (
          <input id="master-correction-replacement" className={control} type="date" value={replacement} onChange={(e) => change(setReplacement, e.target.value)} />
        )}
      </div>
    </fieldset>
    {error&&<p role="alert" className="text-sm text-[var(--color-danger)]">{error}</p>}
    {preview&&<div aria-live="polite" className="space-y-2"><p className="text-sm font-semibold">{preview.count} baris akan diubah.</p>{preview.sample.length>0&&<div className="overflow-x-auto"><table className="w-full text-xs"><thead><tr><th className="text-left p-2">Baris</th><th className="text-left p-2">Sebelum</th><th className="text-left p-2">Sesudah</th></tr></thead><tbody>{preview.sample.map(s=><tr key={s.row_id}><td className="p-2">{s.row_id}</td><td className="p-2">{s.before||'—'}</td><td className="p-2">{s.after}</td></tr>)}</tbody></table></div>}</div>}
    <p className="text-xs text-[var(--color-ink-muted)]">Nilai sebelumnya dicatat dalam riwayat koreksi. Hasil matching yang sudah dibuat perlu dijalankan ulang. Koreksi ini tidak membuat aturan untuk upload berikutnya.</p>
    <div className="flex flex-wrap justify-end gap-2"><button className="px-3 py-2 rounded border border-[var(--color-line)]" disabled={busy} onClick={onClose}>Batal</button><button className="px-3 py-2 rounded border border-[var(--color-line)] disabled:opacity-50" disabled={busy||!code||!month||!year||!replacement} onClick={()=>run(false)}>Lihat perubahan</button><button className="px-3 py-2 rounded bg-[var(--color-brand)] text-white disabled:opacity-50" disabled={busy||!preview?.count} onClick={()=>run(true)}>{busy?'Memproses…':'Simpan perubahan'}</button></div>
  </section>;
}

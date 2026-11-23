import { useId, useState } from 'react';
import { fibres, hairTypes } from './hairProfile';
import type { HairProfile, HairType } from './hairProfile';
import { classifyHair, measureFibre, readHairPhoto } from './hairScan';

const families = ['Lisci', 'Mossi', 'Ricci', 'Molto ricci'];
const guide = 'https://brandassets.lorealpublications.com/power-of-the-collective/docs/240410_LP_POTC_LESSON_IDENTIFYINGHAIRTYPE_EN.pdf';
const shapes = [
  'M5 13H55',
  'M5 15Q30 10 55 14',
  'M5 16Q15 8 28 13T55 11',
  'M5 15Q16 5 28 13T55 11',
  'M5 14C12 1 18 1 26 14S42 26 55 12',
  'M5 15C13 -2 21 -2 28 15S43 28 55 10',
  'M5 15C8 0 27 1 24 13S7 19 16 9 40 4 39 14 24 22 31 11 48 3 55 14',
  'M5 15C8 1 20 2 20 13S6 22 13 12 34 1 34 14 21 23 27 12 48 1 47 14 36 22 40 12 51 3 55 10',
  'M5 16Q7 2 15 5T16 16 9 17 19 7 26 15 20 19 31 7 38 15 32 19 43 7 50 15 44 19 55 8',
  'M5 14q5-14 9-4t-3 7 6-9 8 5-4 3 6-8 8 5-4 3 6-8 8 5-4 3 6-8 8 5',
  'M5 16l4-9 5 10 5-11 5 11 5-11 5 11 5-11 5 11 5-11 6 8',
  'M5 15q3-12 5-4t-2 4 4-6 4 5-2 2 4-7 4 5-2 2 4-7 4 5-2 2 4-7 4 5-2 2 4-7 4 5-2 2 4-7 4 5-2 2 4-7 4 4',
];

export function HairLab({ profile, onProfile }: {
  profile: HairProfile;
  onProfile: (next: HairProfile) => void;
}) {
  const base = useId();
  const [scanning, setScanning] = useState(false);
  const [result, setResult] = useState<ReturnType<typeof classifyHair>>();
  const [scanError, setScanError] = useState('');
  const [file, setFile] = useState<File>();
  const [field, setField] = useState('');
  const [measuring, setMeasuring] = useState(false);
  const [measurement, setMeasurement] = useState<ReturnType<typeof measureFibre>>();
  const [measureError, setMeasureError] = useState('');

  async function scan(photo: File) {
    setScanning(true);
    setResult(undefined);
    setScanError('');
    try {
      const analysis = classifyHair(await readHairPhoto(photo, 660));
      setResult(analysis);
      onProfile({ ...profile, type: analysis.type });
    } catch (error) {
      setScanError(error instanceof Error ? error.message : 'Impossibile analizzare la foto.');
    } finally {
      setScanning(false);
    }
  }

  async function measure() {
    if (!file || !field) return;
    setMeasuring(true);
    setMeasurement(undefined);
    setMeasureError('');
    try {
      const width = Number(field.replace(',', '.'));
      const analysis = measureFibre(await readHairPhoto(file, 1500), width);
      setMeasurement(analysis);
      if (analysis.fibre) onProfile({ ...profile, fibre: analysis.fibre });
    } catch (error) {
      setMeasureError(error instanceof Error ? error.message : 'Impossibile misurare il fusto.');
    } finally {
      setMeasuring(false);
    }
  }

  function chooseType(type: HairType) {
    onProfile({ ...profile, type });
  }

  return <section className="hair-lab" id="analisi-capelli" aria-labelledby={`${base}-title`}>
    <div className="hair-lab-body wrap">
      <div className="hair-analysis">
        <h2 id={`${base}-title`}>Trova il tuo tipo<br />di capello.</h2>
        <p>Fotografa una piccola ciocca asciutta e isolata, senza tirarla, su uno sfondo uniforme a contrasto.</p>
        <div className="hair-upload">
          <label htmlFor={`${base}-photo`}>{scanning ? 'Analisi in corso…' : 'Analizza una foto della ciocca'}</label>
          <input id={`${base}-photo`} type="file" accept="image/jpeg,image/png,image/webp"
            disabled={scanning || measuring} onChange={event => {
              const photo = event.currentTarget.files?.[0];
              if (photo) void scan(photo);
              event.currentTarget.value = '';
            }} />
        </div>
        <div className="hair-result" aria-live="polite">
          {scanError && <p className="notice">{scanError}</p>}
          {result && <p><strong>Stima dalla foto · {result.type}</strong>
            {result.ambiguous ? ` · Confronta anche ${result.ambiguous}.` : '.'} Puoi correggerla nella tabella.</p>}
        </div>
        <fieldset disabled={measuring || scanning} className="fibre-field">
          <legend>Spessore del fusto</legend>
          <div className="fibre-options">
            {fibres.map(item => <button type="button" key={item.value}
              aria-pressed={profile.fibre === item.value}
              onClick={() => onProfile({ ...profile, fibre: profile.fibre === item.value ? null : item.value })}>
              {item.label}
            </button>)}
          </div>
        </fieldset>
        <details className="macro">
          <summary>Misura lo spessore con una macro</summary>
          <p>Fotografa un singolo fusto su uno sfondo uniforme. Calibra la fotocamera con una scala sullo stesso piano e indica la larghezza reale dell’inquadratura.</p>
          <label htmlFor={`${base}-macro`}>Foto macro del fusto</label>
          <input id={`${base}-macro`} type="file" accept="image/jpeg,image/png,image/webp"
            disabled={measuring} onChange={event => {
              setFile(event.currentTarget.files?.[0]);
              setMeasurement(undefined);
              setMeasureError('');
            }} />
          <label htmlFor={`${base}-width`}>Larghezza inquadrata in millimetri</label>
          <div className="macro-field">
            <input id={`${base}-width`} inputMode="decimal" value={field} disabled={measuring}
              onChange={event => {
                setField(event.currentTarget.value);
                setMeasurement(undefined);
                setMeasureError('');
              }} />
            <button type="button" disabled={!file || !field.trim() || measuring || scanning} onClick={() => void measure()}>
              {measuring ? 'Misura in corso…' : 'Misura'}
            </button>
          </div>
          <div className="hair-result" aria-live="polite">
            {measureError && <p className="notice">{measureError}</p>}
            {measurement && <p><strong>Diametro apparente ≈ {measurement.microns} µm</strong>
              {measurement.fibre ? ` · ${fibres.find(item => item.value === measurement.fibre)!.label}.` : ' · Vicino alla soglia. Scegli lo spessore manualmente.'}
            </p>}
          </div>
        </details>
      </div>
      <div className="hair-chart">
        <div className="chart-heading">
          <h3>Tabella dei tipi</h3>
          <a href="#vista-3d">Vedi il modello <span aria-hidden="true">↑</span></a>
        </div>
        <p>Scegli la forma più vicina ai tuoi capelli. Il taglio si aggiorna nella vista 3D.</p>
        {families.map((family, group) => <div className="chart-row" key={family}>
          <h4>{family}</h4>
          <div className="chart-options">
            {hairTypes.slice(group * 3, group * 3 + 3).map((item, i) => <button key={item.type} type="button"
              disabled={scanning || measuring} aria-pressed={profile.type === item.type} onClick={() => chooseType(item.type)}>
              <span className="chart-mark">
                <strong>{item.type}</strong>
                <svg width="60" height="26" viewBox="0 0 60 26" fill="none" aria-hidden="true">
                  <path d={shapes[group * 3 + i]} stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </span>
              <small>{item.label}</small>
            </button>)}
          </div>
        </div>)}
        <a className="chart-source" href={guide} target="_blank" rel="noreferrer">Fonte della classificazione · L’Oréal Professionnel</a>
      </div>
    </div>
  </section>;
}

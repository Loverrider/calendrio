import { useEffect, useRef, useState } from 'react';
import type { Specimen, SpecimenView } from '../viewer/specimen';
import './atlas-preview.css';

const views = [
  { id: 'surface', label: 'Surface', alt: 'Outer surface of the synthetic face' },
  { id: 'cutaway', label: 'Cutaway', alt: 'Cutaway showing the face and skull of the synthetic model' },
  { id: 'skeleton', label: 'Skeleton', alt: 'Skull and mandible of the synthetic model' },
] as const;

export function AtlasPreview() {
  const [view, setView] = useState<SpecimenView>('cutaway');
  const [live, setLive] = useState(false);
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<Specimen>();
  const selected = views.find(({ id }) => id === view)!;

  useEffect(() => {
    const element = canvas.current;
    if (!element || typeof window.matchMedia !== 'function') return;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    let disposed = false;
    let attempt = 0;
    const reset = () => {
      scene.current?.dispose();
      scene.current = undefined;
      setLive(false);
    };
    const mount = async () => {
      const generation = ++attempt;
      reset();
      if (reduced.matches || !window.WebGL2RenderingContext) return;
      try {
        const { mountSpecimen } = await import('../viewer/specimen');
        if (disposed || generation !== attempt) return;
        const mounted = await mountSpecimen(element, () => disposed || generation !== attempt, reset);
        if (disposed || generation !== attempt) { mounted?.dispose(); return; }
        scene.current = mounted;
        setLive(Boolean(mounted));
      } catch {
        // The poster stays visible if the geometry or the renderer cannot load.
      }
    };
    void mount();
    reduced.addEventListener('change', mount);
    return () => {
      disposed = true;
      reduced.removeEventListener('change', mount);
      scene.current?.dispose();
      scene.current = undefined;
    };
  }, []);

  useEffect(() => { if (live) scene.current?.show(view); }, [live, view]);

  return (
    <div className="atlas-preview hero__stage" data-enter-media="" data-visual="" data-live={live}
      role="group" aria-label="Synthetic phantom">
      <div className="atlas-preview__field" aria-hidden="true">
        <div className="atlas-preview__reticle" />
        <i /><i /><i /><i />
      </div>
      <div className="atlas-preview__scene">
        {!live && <img
          className="atlas-preview__image is-cutout"
          src={`/specimen/plate-${view}.webp`}
          width={800}
          height={800}
          alt={selected.alt}
          fetchPriority={view === 'cutaway' ? 'high' : 'auto'}
        />}
        <canvas
          ref={canvas}
          className="atlas-preview__canvas"
          aria-label={`${selected.alt}. Drag or use the arrow keys to rotate.`}
          aria-hidden={!live}
          tabIndex={live ? 0 : -1}
        />
      </div>
      <div className="atlas-preview__dock">
        {live && <span className="atlas-preview__hint" aria-hidden="true">Drag to rotate ⤢</span>}
        <div className="atlas-preview__controls" role="group" aria-label="Specimen view">
          {views.map(({ id, label }) => (
            <button className="atlas-preview__view" type="button" key={id} aria-pressed={id === view} onClick={() => setView(id)}>
              {label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

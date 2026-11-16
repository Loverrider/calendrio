import { gradientCss } from '../core/colormap';
import { fmtNum } from '../core/format';
import { useStudyStore } from '../store/studyStore';

export function Legend({ kind }: { kind: 'displacement' | 'uncertainty' }) {
  const range = useStudyStore((s) => s.scalarRanges[kind]);
  const cmap = kind === 'displacement' ? 'viridis' : 'magma';
  const title = kind === 'displacement' ? '|Displacement| (mm)' : 'Uncertainty: displacement std (mm)';
  return (
    <div className="legend" data-testid="legend" role="img" aria-label={`${title} colour legend`}>
      <div className="legend-title">{title}</div>
      <div className="legend-body">
        <div className="legend-bar" style={{ background: gradientCss(cmap, 'to top') }} />
        <div className="legend-ticks">
          <span data-testid="legend-max">{range ? `${fmtNum(range[1], 2)} mm` : 'n/a'}</span>
          <span data-testid="legend-min">{range ? `${fmtNum(range[0], 2)} mm` : 'n/a'}</span>
        </div>
      </div>
      {!range && <div className="legend-note">Attribute not present in the loaded meshes.</div>}
    </div>
  );
}

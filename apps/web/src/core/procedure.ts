import type { GenioplastyPlan, SimulationRequest } from '../api/types';

export interface ProcedureFormValues {
  plan: GenioplastyPlan;
  material_model: 'linear' | 'neo_hookean';
  ensemble_samples: number;
  target_edge_mm: number;
}

export function validateProcedure(f: ProcedureFormValues): string[] {
  const errs: string[] = [];
  const n = f.plan.plane_normal;
  if (Math.hypot(n[0], n[1], n[2]) < 1e-6) errs.push('Plane normal must be non-zero.');
  if (!(f.plan.roi_radius_mm > 0)) errs.push('ROI radius must be > 0 mm.');
  if (!Number.isInteger(f.ensemble_samples) || f.ensemble_samples < 0 || f.ensemble_samples > 32)
    errs.push('Ensemble samples must be an integer from 0 to 32.');
  if (!(f.target_edge_mm > 0)) errs.push('Target edge must be > 0 mm.');
  const all = [...f.plan.plane_point_mm, ...n, ...f.plan.translation_mm, ...f.plan.rotation_deg];
  if (all.some((v) => !Number.isFinite(v))) errs.push('All plan values must be finite numbers.');
  return errs;
}

export function toRequest(f: ProcedureFormValues): SimulationRequest {
  return {
    procedure: 'genioplasty',
    plan: f.plan,
    material_model: f.material_model,
    ensemble_samples: f.ensemble_samples,
    target_edge_mm: f.target_edge_mm,
  };
}

export const PROCEDURE_FAMILIES: Array<{ id: string; label: string; implemented: boolean }> = [
  { id: 'genioplasty', label: 'Genioplasty (chin osteotomy)', implemented: true },
  { id: 'orthognathic', label: 'Orthognathic surgery', implemented: false },
  { id: 'mandibular_osteotomy', label: 'Mandibular osteotomies', implemented: false },
  { id: 'maxillary_osteotomy', label: 'Maxillary osteotomies', implemented: false },
  { id: 'rhinoplasty', label: 'Rhinoplasty', implemented: false },
  { id: 'soft_tissue', label: 'Soft-tissue procedures', implemented: false },
];

// Geometry v2 pipeline (pure data in, pure data out; runs in a worker or inline):
//   photos' landmarks + masks + intrinsics -> joint multi-view fit (fitHead) -> iris scale -> one similarity transform
//   onto the v1 scene frame (placement and scale only, never the shape) -> everything the head builder needs.
import {
  type Intrinsics, type Pose, type Vec2, type Vec3, norm3, sub3, rotationAngleDeg, identity3,
} from './camera';
import { fitHead, signedDistanceField, type FitView, type Skull } from './fitHead';
import { estimateIrisScale } from './irisScale';
import { applySimilarity, applySimilarityToPose, umeyama } from './similarity';

// Midline landmarks that lie on the front contour of a profile silhouette (nose bridge to chin).
export const profileAnchors = [152, 175, 199, 200, 18, 17, 0, 164, 2, 1, 4, 5, 195, 197];

export type PipelineView = {
  role: 'front' | 'right' | 'left';
  // Nominal azimuth, bench convention (front 0, right +90, left -90).
  yawDeg: number;
  // Pixel size of the decoded photo (the coordinate system of the landmarks and of the intrinsics).
  width: number;
  height: number;
  intrinsics: Intrinsics;
  // MediaPipe landmarks in pixels (478 with the iris). Only the front view uses them.
  landmarks?: Vec2[];
  // Segmenter categories (0 background, 1 hair, 2 body skin, 3 face skin, ...) on a grid of labelWidth x labelHeight.
  labels: Uint8Array;
  labelWidth: number;
  labelHeight: number;
  // Profiles: pixel position of the nose tip.
  noseAnchor?: Vec2;
};

export type PipelineInput = {
  views: PipelineView[];
  // Canonical landmarks (468, centimetres).
  canonical: Vec3[];
  // Landmark positions of the v1 front fit, in the v1 scene frame: the target of the placement similarity.
  reference: Vec3[];
  // Iteration budget of the fit (default: the fit's own).
  maxIterations?: number;
  silhouetteRotationPriorSigmaDeg?: number;
};

export type SceneSkull = Skull & { cx: number };

export type PipelineResult = {
  // 468 landmarks in the v1 scene frame (v2 shape).
  landmarks: Vec3[];
  // Per input view, in the same order: pose scene -> camera (OpenCV) in v1 scene units.
  poses: Pose[];
  intrinsics: Intrinsics[];
  // Skull ellipsoid in the v1 scene frame (axis aligned; the placement rotation is ignored, see similarity.rotationDeg).
  skull: SceneSkull;
  similarity: { scale: number; rotationDeg: number; rmsUnits: number };
  // metres per scene unit from the iris, with its 95% interval; undefined if the iris points are missing.
  scale?: { metersPerUnit: number; sigmaRel: number; interval: [number, number]; irisDiameterUnits: number };
  fit: { views: ReturnType<typeof fitHead>['report']['views']; iterations: number; converged: boolean; timeMs: number };
  timings: { fieldMs: number; fitMs: number };
};

const isForeground = (value: number) => value >= 1 && value <= 3;
const isSkin = (value: number) => value === 2 || value === 3;

// Nearest-neighbour halving of a label grid keeps the distance fields cheap on large masks.
function field(view: PipelineView) {
  let { labels, labelWidth: width, labelHeight: height } = view;
  if (Math.max(width, height) > 700) {
    const w = Math.ceil(width / 2), h = Math.ceil(height / 2);
    const half = new Uint8Array(w * h);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) half[y * w + x] = labels[Math.min(height - 1, 2 * y) * width + Math.min(width - 1, 2 * x)];
    labels = half; width = w; height = h;
  }
  return signedDistanceField(labels, width, height, isForeground, isSkin);
}

export function runGeometry(input: PipelineInput): PipelineResult {
  const { views, canonical, reference } = input;
  const startedField = performance.now();
  const fitViews: FitView[] = views.map(view => {
    const base = {
      role: view.role, yawDeg: view.yawDeg, width: view.width, height: view.height, intrinsics: view.intrinsics, sdf: field(view),
    };
    if (view.landmarks) {
      return { ...base, landmarks: view.landmarks.slice(0, 468) };
    }
    return { ...base, silhouetteLandmarks: profileAnchors, noseAnchor: view.noseAnchor };
  });
  const fieldMs = performance.now() - startedField;
  const fit = fitHead({ views: fitViews, canonical, maxIterations: input.maxIterations, silhouetteRotationPriorSigmaDeg: input.silhouetteRotationPriorSigmaDeg });

  const frontIndex = views.findIndex(view => view.landmarks);
  let scale: PipelineResult['scale'];
  if (frontIndex >= 0 && views[frontIndex].landmarks!.length >= 478) {
    const iris = estimateIrisScale({
      landmarks: views[frontIndex].landmarks!, landmarks3D: fit.landmarks3D,
      intrinsics: fit.intrinsics[frontIndex], pose: fit.poses[frontIndex],
    });
    if (iris) scale = { metersPerUnit: iris.metersPerUnit, sigmaRel: iris.sigmaRel, interval: iris.interval, irisDiameterUnits: iris.irisDiameterUnits };
  }

  // One similarity (scale, rotation, translation) onto the v1 frame of the same photos.
  const similarity = umeyama(fit.landmarks3D, reference);
  const landmarks = fit.landmarks3D.map(p => applySimilarity(similarity, p));
  let sum = 0;
  landmarks.forEach((p, i) => { sum += norm3(sub3(p, reference[i])) ** 2; });
  const poses = fit.poses.map(pose => applySimilarityToPose(similarity, pose));
  const center = applySimilarity(similarity, [0, fit.skull.cy, fit.skull.cz]);
  const s = similarity.scale;
  if (scale) {
    // One canonical unit is `s` scene units: metres per scene unit = metres per canonical unit / s.
    scale = {
      ...scale, metersPerUnit: scale.metersPerUnit / s,
      interval: [scale.interval[0] / s, scale.interval[1] / s], irisDiameterUnits: scale.irisDiameterUnits * s,
    };
  }
  return {
    landmarks, poses, intrinsics: fit.intrinsics,
    skull: { cx: center[0], cy: center[1], cz: center[2], a: fit.skull.a * s, b: fit.skull.b * s, c: fit.skull.c * s },
    similarity: { scale: s, rotationDeg: rotationAngleDeg(identity3(), similarity.R), rmsUnits: Math.sqrt(sum / landmarks.length) },
    scale,
    fit: { views: fit.report.views, iterations: fit.report.iterations, converged: fit.report.converged, timeMs: fit.report.timeMs },
    timings: { fieldMs, fitMs: fit.report.timeMs },
  };
}

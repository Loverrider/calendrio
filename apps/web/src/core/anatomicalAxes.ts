export type AnatomicalAxis = 'sagittal' | 'coronal' | 'axial';

/** Index of the LPS coordinate that an anatomical plane is perpendicular to. */
export const AXIS_LPS_INDEX: Record<AnatomicalAxis, 0 | 1 | 2> = {
  sagittal: 0, // x: Left(+)/Right(-)
  coronal: 1, // y: Posterior(+)/Anterior(-)
  axial: 2, // z: Superior(+)/Inferior(-)
};

export const AXIS_LABEL: Record<AnatomicalAxis, string> = {
  sagittal: 'Sagittal (x, + = Left)',
  coronal: 'Coronal (y, + = Posterior)',
  axial: 'Axial (z, + = Superior)',
};

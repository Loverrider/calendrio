// A/B switch: perspective multi-view fit (v2) is the default; `?geometry=v1` selects the original head fit for comparison.
export const geometryV2 = () => typeof location === 'undefined' || new URLSearchParams(location.search).get('geometry') !== 'v1';

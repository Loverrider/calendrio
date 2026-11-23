export const hairTypes = [
  { type: '1A', label: 'Liscio piatto', wave: .002, turns: 0, volume: .80, fall: 1.10, spread: 1.00 },
  { type: '1B', label: 'Liscio con corpo', wave: .006, turns: .35, volume: .92, fall: 1.06, spread: 1.02 },
  { type: '1C', label: 'Liscio con pieghe', wave: .012, turns: .56, volume: 1.04, fall: 1.02, spread: 1.04 },
  { type: '2A', label: 'Onde leggere', wave: .019, turns: .72, volume: 1.03, fall: 1.00, spread: 1.02 },
  { type: '2B', label: 'Onde definite', wave: .032, turns: .91, volume: 1.10, fall: .96, spread: 1.04 },
  { type: '2C', label: 'Onde marcate', wave: .045, turns: 1.16, volume: 1.17, fall: .92, spread: 1.05 },
  { type: '3A', label: 'Ricci larghi', wave: .057, turns: 1.46, volume: 1.23, fall: .87, spread: 1.04 },
  { type: '3B', label: 'Ricci elastici', wave: .051, turns: 1.98, volume: 1.30, fall: .82, spread: 1.03 },
  { type: '3C', label: 'Ricci stretti', wave: .044, turns: 2.66, volume: 1.36, fall: .77, spread: 1.03 },
  { type: '4A', label: 'Spirali fitte', wave: .036, turns: 3.24, volume: 1.42, fall: .72, spread: 1.02 },
  { type: '4B', label: 'Ricci a zigzag', wave: .031, turns: 3.85, volume: 1.48, fall: .68, spread: 1.01 },
  { type: '4C', label: 'Ricci molto compatti', wave: .025, turns: 4.65, volume: 1.54, fall: .64, spread: 1.00 },
] as const;

export type HairType = typeof hairTypes[number]['type'];
export type Fibre = 'fine' | 'media' | 'spessa';
export type HairProfile = { type: HairType; fibre: Fibre | null };
export const demoHair: HairProfile = { type: '2B', fibre: null };
export const fibres = [
  { value: 'fine', label: 'Fine' },
  { value: 'media', label: 'Medio' },
  { value: 'spessa', label: 'Spesso' },
] as const;

export function hairPreset(profile: HairProfile) {
  const texture = hairTypes.find(row => row.type === profile.type)!;
  const fibre = profile.fibre === 'fine' ? .83 : profile.fibre === 'spessa' ? 1.20 : 1;
  return {
    ...texture,
    fibre,
    volume: texture.volume * (.86 + .14 * fibre),
    fall: texture.fall * (1.13 - .13 * fibre),
  };
}

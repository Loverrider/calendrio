import { describe, expect, it } from 'vitest';
import { readExif } from './exif';

type Entry = { tag: number; type: number; value: number | [number, number] };

// Builds a JPEG with one APP1/Exif segment: IFD0 (the given entries plus the Exif IFD pointer) and an Exif IFD.
// Layout of the TIFF block: header (8) | IFD0 | Exif IFD | data area (rationals).
function buildJpeg(little: boolean, ifd0: Entry[], exif: Entry[], extraBefore: number[][] = []): Uint8Array {
  const put = (target: number[], value: number, size: number) => {
    for (let i = 0; i < size; i++) target.push(Math.floor(value / 2 ** (8 * (little ? i : size - 1 - i))) & 255);
  };
  const ifdSize = (count: number) => 2 + count * 12 + 4;
  const exifStart = 8 + ifdSize(ifd0.length + 1);
  const dataBase = exifStart + ifdSize(exif.length);
  const area: number[] = [];
  const tiff: number[] = little ? [0x49, 0x49] : [0x4d, 0x4d];
  put(tiff, 42, 2);
  put(tiff, 8, 4);
  const writeIfd = (entries: Entry[]) => {
    put(tiff, entries.length, 2);
    for (const entry of [...entries].sort((a, b) => a.tag - b.tag)) {
      put(tiff, entry.tag, 2); put(tiff, entry.type, 2); put(tiff, 1, 4);
      if (entry.type === 5) {
        const [numerator, denominator] = entry.value as [number, number];
        put(tiff, dataBase + area.length, 4);
        put(area, numerator, 4); put(area, denominator, 4);
      } else if (entry.type === 3) {
        put(tiff, entry.value as number, 2); put(tiff, 0, 2);
      } else {
        put(tiff, entry.value as number, 4);
      }
    }
    put(tiff, 0, 4);
  };
  writeIfd([...ifd0, { tag: 0x8769, type: 4, value: exifStart }]);
  writeIfd(exif);
  tiff.push(...area);
  const payload = [0x45, 0x78, 0x69, 0x66, 0, 0, ...tiff];
  const length = payload.length + 2;
  return Uint8Array.from([0xff, 0xd8, ...extraBefore.flat(), 0xff, 0xe1, length >> 8, length & 255, ...payload, 0xff, 0xd9]);
}

const ifd0: Entry[] = [{ tag: 0x0112, type: 3, value: 6 }, { tag: 0x0100, type: 4, value: 4000 }];
const exifTags: Entry[] = [
  { tag: 0x920a, type: 5, value: [2330, 1000] },
  { tag: 0xa405, type: 3, value: 26 },
  { tag: 0xa002, type: 4, value: 4000 },
  { tag: 0xa003, type: 4, value: 3000 },
];
const jfif = [0xff, 0xe0, 0x00, 0x10, 0x4a, 0x46, 0x49, 0x46, 0, 1, 1, 0, 0, 1, 0, 1, 0, 0];

describe('readExif', () => {
  for (const little of [true, false]) {
    it(`reads orientation, focal lengths and size (${little ? 'little' : 'big'} endian)`, () => {
      const exif = readExif(buildJpeg(little, ifd0, exifTags));
      expect(exif.orientation).toBe(6);
      expect(exif.focalLength).toBeCloseTo(2.33, 9);
      expect(exif.focalLengthIn35mm).toBe(26);
      expect(exif.width).toBe(4000);
      expect(exif.height).toBe(3000);
    });
  }

  it('skips an APP0 segment placed before the Exif one', () => {
    expect(readExif(buildJpeg(true, ifd0, exifTags, [jfif])).focalLengthIn35mm).toBe(26);
  });

  it('accepts a typed array view with a byte offset and an ArrayBuffer', () => {
    const jpeg = buildJpeg(false, ifd0, exifTags);
    const padded = new Uint8Array(jpeg.length + 10);
    padded.set(jpeg, 7);
    expect(readExif(padded.subarray(7, 7 + jpeg.length)).focalLengthIn35mm).toBe(26);
    expect(readExif(jpeg.buffer.slice(0) as ArrayBuffer).orientation).toBe(6);
  });

  it('returns only the tags that are present', () => {
    const exif = readExif(buildJpeg(true, [], [{ tag: 0xa405, type: 3, value: 35 }]));
    expect(exif).toEqual({ focalLengthIn35mm: 35 });
  });

  it('ignores an invalid orientation and a zero denominator', () => {
    const exif = readExif(buildJpeg(true, [{ tag: 0x0112, type: 3, value: 99 }], [{ tag: 0x920a, type: 5, value: [5, 0] }]));
    expect(exif).toEqual({});
  });

  it('returns {} for non-JPEG, empty, truncated and random input without throwing', () => {
    expect(readExif(new Uint8Array(0))).toEqual({});
    expect(readExif(new Uint8Array([1, 2, 3, 4, 5]))).toEqual({});
    expect(readExif(Uint8Array.from([0xff, 0xd8, 0xff, 0xd9]))).toEqual({});
    const jpeg = buildJpeg(true, ifd0, exifTags);
    for (let length = 0; length < jpeg.length; length++) {
      expect(() => readExif(jpeg.subarray(0, length))).not.toThrow();
    }
    let seed = 12345;
    const random = () => (seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff;
    for (let trial = 0; trial < 300; trial++) {
      const copy = Uint8Array.from(jpeg);
      for (let k = 0; k < 6; k++) copy[Math.floor(random() * copy.length)] = Math.floor(random() * 256);
      expect(() => readExif(copy)).not.toThrow();
    }
  });
});

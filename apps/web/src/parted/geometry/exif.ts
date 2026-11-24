// Minimal JPEG EXIF reader: APP1 "Exif" segment, TIFF header (II or MM), IFD0 and the Exif sub-IFD.
// It only extracts what the camera model needs and never throws: any malformed input gives {}.

export type ExifData = {
  // 1..8, as defined by EXIF (1 = upright).
  orientation?: number;
  // Millimetres.
  focalLength?: number;
  // 35 mm equivalent focal length in millimetres.
  focalLengthIn35mm?: number;
  // Pixel dimensions declared by the file (Exif PixelX/YDimension, or IFD0 ImageWidth/ImageLength).
  width?: number;
  height?: number;
};

const TAG_IMAGE_WIDTH = 0x0100;
const TAG_IMAGE_LENGTH = 0x0101;
const TAG_ORIENTATION = 0x0112;
const TAG_EXIF_IFD = 0x8769;
const TAG_FOCAL_LENGTH = 0x920a;
const TAG_PIXEL_X = 0xa002;
const TAG_PIXEL_Y = 0xa003;
const TAG_FOCAL_35 = 0xa405;

const TYPE_BYTE = 1, TYPE_SHORT = 3, TYPE_LONG = 4, TYPE_RATIONAL = 5;
const typeSize: Record<number, number> = { 1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 9: 4, 10: 8 };
const MAX_ENTRIES = 512;

type Reader = { view: DataView; base: number; little: boolean };

function readNumber(reader: Reader, type: number, offset: number): number | undefined {
  const { view, little } = reader;
  const size = typeSize[type];
  if (!size || offset < 0 || offset + size > view.byteLength) return undefined;
  switch (type) {
    case TYPE_BYTE: return view.getUint8(offset);
    case TYPE_SHORT: return view.getUint16(offset, little);
    case TYPE_LONG: return view.getUint32(offset, little);
    case TYPE_RATIONAL: {
      const numerator = view.getUint32(offset, little), denominator = view.getUint32(offset + 4, little);
      return denominator === 0 ? undefined : numerator / denominator;
    }
    default: return undefined;
  }
}

// First value of an IFD entry. Values wider than 4 bytes live at an offset relative to the TIFF header.
function entryValue(reader: Reader, entry: number): { tag: number; value: number | undefined } {
  const { view, base, little } = reader;
  const tag = view.getUint16(entry, little);
  const type = view.getUint16(entry + 2, little);
  const count = view.getUint32(entry + 4, little);
  const size = typeSize[type];
  if (!size || count < 1) return { tag, value: undefined };
  const inline = size * count <= 4;
  const valueOffset = inline ? entry + 8 : base + view.getUint32(entry + 8, little);
  return { tag, value: readNumber(reader, type, valueOffset) };
}

function readIfd(reader: Reader, ifdOffset: number, visit: (tag: number, value: number | undefined) => void) {
  const { view, base, little } = reader;
  const start = base + ifdOffset;
  if (ifdOffset < 8 || start + 2 > view.byteLength) return;
  const count = Math.min(view.getUint16(start, little), MAX_ENTRIES);
  for (let i = 0; i < count; i++) {
    const entry = start + 2 + i * 12;
    if (entry + 12 > view.byteLength) return;
    const { tag, value } = entryValue(reader, entry);
    visit(tag, value);
  }
}

function parseTiff(view: DataView, base: number): ExifData {
  const out: ExifData = {};
  if (base + 8 > view.byteLength) return out;
  const order = view.getUint16(base, false);
  if (order !== 0x4949 && order !== 0x4d4d) return out;
  const little = order === 0x4949;
  if (view.getUint16(base + 2, little) !== 42) return out;
  const reader: Reader = { view, base, little };
  let exifIfd: number | undefined;
  const positive = (value: number | undefined) => value !== undefined && Number.isFinite(value) && value > 0 ? value : undefined;
  readIfd(reader, view.getUint32(base + 4, little), (tag, value) => {
    if (tag === TAG_ORIENTATION && value !== undefined && value >= 1 && value <= 8) out.orientation = value;
    else if (tag === TAG_EXIF_IFD) exifIfd = value;
    else if (tag === TAG_IMAGE_WIDTH) out.width ??= positive(value);
    else if (tag === TAG_IMAGE_LENGTH) out.height ??= positive(value);
  });
  if (exifIfd !== undefined) {
    readIfd(reader, exifIfd, (tag, value) => {
      if (tag === TAG_FOCAL_LENGTH) out.focalLength = positive(value);
      else if (tag === TAG_FOCAL_35) out.focalLengthIn35mm = positive(value);
      else if (tag === TAG_PIXEL_X) out.width = positive(value);
      else if (tag === TAG_PIXEL_Y) out.height = positive(value);
    });
  }
  for (const key of Object.keys(out) as Array<keyof ExifData>) if (out[key] === undefined) delete out[key];
  return out;
}

export function readExif(bytes: ArrayBuffer | ArrayBufferView): ExifData {
  try {
    const view = bytes instanceof ArrayBuffer
      ? new DataView(bytes)
      : new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    if (view.byteLength < 4 || view.getUint16(0, false) !== 0xffd8) return {};
    let offset = 2;
    while (offset + 4 <= view.byteLength) {
      if (view.getUint8(offset) !== 0xff) return {};
      const marker = view.getUint8(offset + 1);
      if (marker === 0xff) { offset++; continue; } // fill byte
      if (marker === 0xda || marker === 0xd9) return {}; // start of scan / end of image: no EXIF before it
      if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd8)) { offset += 2; continue; } // no payload
      const length = view.getUint16(offset + 2, false);
      if (length < 2) return {};
      const end = Math.min(offset + 2 + length, view.byteLength);
      if (marker === 0xe1 && end - offset >= 4 + 6 + 8
        && view.getUint32(offset + 4, false) === 0x45786966 // "Exif"
        && view.getUint16(offset + 8, false) === 0) {
        // Truncate the view to the segment so offsets cannot read past it.
        const segment = new DataView(view.buffer, view.byteOffset + offset + 10, end - offset - 10);
        return parseTiff(segment, 0);
      }
      offset += 2 + length;
    }
    return {};
  } catch {
    return {};
  }
}

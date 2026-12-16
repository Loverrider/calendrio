// Genera icone PNG (cerchio scuro con anello luminoso) senza dipendenze.
import zlib from "node:zlib";
import fs from "node:fs";

function crc(buf) {
  let c, crcv = 0xffffffff;
  for (const b of buf) {
    c = (crcv ^ b) & 0xff;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    crcv = (crcv >>> 8) ^ c;
  }
  return (crcv ^ 0xffffffff) >>> 0;
}
const chunk = (type, data) => {
  const len = Buffer.alloc(4); len.writeUInt32BE(data.length);
  const td = Buffer.concat([Buffer.from(type), data]);
  const c = Buffer.alloc(4); c.writeUInt32BE(crc(td));
  return Buffer.concat([len, td, c]);
};
function png(size, maskable) {
  const raw = Buffer.alloc((size * 4 + 1) * size);
  const cx = size / 2, R = size * (maskable ? 0.3 : 0.38);
  for (let y = 0; y < size; y++) {
    raw[y * (size * 4 + 1)] = 0;
    for (let x = 0; x < size; x++) {
      const d = Math.hypot(x + 0.5 - cx, y + 0.5 - cx);
      const ring = Math.exp(-(((d - R) / (size * 0.025)) ** 2));
      const glow = Math.exp(-(((d - R) / (size * 0.09)) ** 2)) * 0.25;
      const v = Math.min(1, ring + glow);
      const o = y * (size * 4 + 1) + 1 + x * 4;
      raw[o] = Math.round(5 + v * 150);
      raw[o + 1] = Math.round(6 + v * 190);
      raw[o + 2] = Math.round(10 + v * 245);
      raw[o + 3] = 255;
    }
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(size, 0); ihdr.writeUInt32BE(size, 4); ihdr[8] = 8; ihdr[9] = 6;
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", zlib.deflateSync(raw)), chunk("IEND", Buffer.alloc(0))]);
}
fs.mkdirSync("public/icons", { recursive: true });
fs.writeFileSync("public/icons/icon-192.png", png(192, false));
fs.writeFileSync("public/icons/icon-512.png", png(512, false));
fs.writeFileSync("public/icons/maskable-512.png", png(512, true));

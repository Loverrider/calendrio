import * as THREE from 'three';

type PortraitDetail = { height: number; supersample: number; tile: number; samples: number; width?: number; transparent?: boolean };
const toSRGB = (linear: number) => {
  const x = Math.max(0, Math.min(linear, 1));
  return Math.round(255 * (x < .0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - .055));
};
const srgb8 = Uint8Array.from({ length: 1021 }, (_, i) => toSRGB(i / 1020));
// A lookup avoids float decoding and power functions in the per-pixel resolve loop.
const halfLinear = Float32Array.from({ length: 0x3c01 }, (_, value) => THREE.DataUtils.fromHalfFloat(value));

function resolveTile(context: CanvasRenderingContext2D, pixels: Uint8Array | Uint16Array, half: boolean,
  stride: number, scale: number, left: number, top: number, width: number, height: number) {
  const image = context.createImageData(width, height);
  const samples = scale * scale;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const dst = (y * width + x) * 4;
      const src = ((height - 1 - y) * scale * stride + x * scale) * 4;
      for (let c = 0; c < 3; c++) {
        const i = src + c;
        const j = i + stride * 4;
        const v = pixels[i], a = pixels[i + 4], b = pixels[j], d = pixels[j + 4];
        if (half) {
          const get = (k: number) => halfLinear[k & 0x8000 ? 0 : Math.min(0x3c00, k)];
          image.data[dst + c] = toSRGB((get(v) + (scale === 2 ? get(a) + get(b) + get(d) : 0)) / samples);
        } else {
          image.data[dst + c] = srgb8[scale === 2 ? v + a + b + d : v * 4];
        }
      }
      image.data[dst + 3] = 255;
    }
  }
  context.putImageData(image, left, top);
}

// Transparent mode: the scene is rendered over black and over white; the difference gives the exact coverage (alpha)
// and the black render the premultiplied colour, so anti-aliased edges and fibres keep a correct straight-alpha PNG.
function resolveTransparentTile(context: CanvasRenderingContext2D, onBlack: Uint8Array | Uint16Array, onWhite: Uint8Array | Uint16Array,
  half: boolean, stride: number, scale: number, left: number, top: number, width: number, height: number) {
  const image = context.createImageData(width, height);
  const samples = scale * scale;
  const get = (value: number) => half ? halfLinear[value & 0x8000 ? 0 : Math.min(0x3c00, value)] : value / 255;
  const average = (pixels: Uint8Array | Uint16Array, src: number, channel: number) => {
    let sum = 0;
    for (let dy = 0; dy < scale; dy++) {
      for (let dx = 0; dx < scale; dx++) sum += get(pixels[src + (dy * stride + dx) * 4 + channel]);
    }
    return sum / samples;
  };
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const dst = (y * width + x) * 4;
      const src = ((height - 1 - y) * scale * stride + x * scale) * 4;
      const black = [average(onBlack, src, 0), average(onBlack, src, 1), average(onBlack, src, 2)];
      const white = [average(onWhite, src, 0), average(onWhite, src, 1), average(onWhite, src, 2)];
      const alpha = Math.max(0, Math.min(1, 1 - ((white[0] - black[0]) + (white[1] - black[1]) + (white[2] - black[2])) / 3));
      for (let c = 0; c < 3; c++) image.data[dst + c] = alpha > 1e-3 ? toSRGB(black[c] / alpha) : 0;
      image.data[dst + 3] = Math.round(alpha * 255);
    }
  }
  context.putImageData(image, left, top);
}

export async function renderPortrait(renderer: THREE.WebGLRenderer, scene: THREE.Scene,
  camera: THREE.PerspectiveCamera, detail: PortraitDetail, signal: AbortSignal,
  progress: (fraction: number) => void, prepare: (height: number, samples: number) => void) {
  const { height, supersample: scale } = detail;
  const width = detail.width ?? Math.round(height * .8);
  const gl = renderer.getContext() as WebGL2RenderingContext;
  if (gl.isContextLost()) throw new Error('Contesto grafico perso.');
  const maxRenderbuffer = gl.getParameter(gl.MAX_RENDERBUFFER_SIZE) as number;
  const tile = Math.min(detail.tile, Math.floor(maxRenderbuffer / scale), Math.floor(renderer.capabilities.maxTextureSize / scale));
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const transparent = detail.transparent === true;
  const context = canvas.getContext('2d', { alpha: transparent })!;
  const samples = detail.samples;
  const half = Boolean(gl.getExtension('EXT_color_buffer_float')) && samples <= (gl.getInternalformatParameter(
    gl.RENDERBUFFER, gl.RGBA16F, gl.SAMPLES,
  ) as Int32Array)[0];
  const target = new THREE.WebGLRenderTarget(1, 1, {
    type: half ? THREE.HalfFloatType : THREE.UnsignedByteType,
    samples,
  });
  const pixels = new (half ? Uint16Array : Uint8Array)(tile * tile * scale * scale * 4);
  const whitePixels = transparent ? new (half ? Uint16Array : Uint8Array)(pixels.length) : undefined;
  const columns = Math.ceil(width / tile);
  const rows = Math.ceil(height / tile);
  let completed = 0;
  try {
    for (let top = 0; top < height; top += tile) {
      for (let left = 0; left < width; left += tile) {
        await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
        signal.throwIfAborted();
        if (gl.isContextLost()) throw new Error('Contesto grafico perso.');
        const w = Math.min(tile, width - left), h = Math.min(tile, height - top);
        target.setSize(w * scale, h * scale);
        camera.setViewOffset(width * scale, height * scale, left * scale, top * scale, w * scale, h * scale);
        const previous = renderer.getRenderTarget();
        const color = renderer.getClearColor(new THREE.Color());
        const alpha = renderer.getClearAlpha();
        try {
          // setViewOffset increases the projection scale in proportion to the tile height.
          prepare(h * scale, samples);
          renderer.setClearColor(transparent ? '#000000' : '#302c26', 1);
          renderer.setRenderTarget(target);
          renderer.render(scene, camera);
          renderer.readRenderTargetPixels(target, 0, 0, w * scale, h * scale, pixels);
          if (whitePixels) {
            renderer.setClearColor('#ffffff', 1);
            renderer.setRenderTarget(target);
            renderer.render(scene, camera);
            renderer.readRenderTargetPixels(target, 0, 0, w * scale, h * scale, whitePixels);
          }
          if (gl.isContextLost() || gl.getError() !== gl.NO_ERROR) throw new Error('Rendering locale incompleto.');
        } finally {
          renderer.setRenderTarget(previous);
          renderer.setClearColor(color, alpha);
        }
        if (whitePixels) resolveTransparentTile(context, pixels, whitePixels, half, w * scale, scale, left, top, w, h);
        else resolveTile(context, pixels, half, w * scale, scale, left, top, w, h);
        progress(++completed / (columns * rows));
      }
    }
    const blob = await new Promise<Blob>((resolve, reject) => canvas.toBlob(
      file => file ? resolve(file) : reject(new Error('Impossibile salvare il PNG.')), 'image/png',
    ));
    signal.throwIfAborted();
    return { blob, width, height };
  } finally {
    target.dispose();
    canvas.width = canvas.height = 1;
  }
}

export const limit = 6 * 1024 * 1024;
export class ImageProblem extends Error {}

export function checkBatch(files) {
  if (files.length > 3) throw new ImageProblem('每批最多 3 张，请分批补拍。');
  if (files.some(file => file.size > limit) || files.reduce((n, f) => n + f.size, 0) > 3 * limit)
    throw new ImageProblem('单图不能超过 6 MiB，每批最多 18 MiB。');
}

function checkFormat(type, bytes) {
  const view = new DataView(bytes);
  const code = i => view.getUint32(i);
  if (type === 'image/jpeg' && view.getUint16(0) === 0xffd8) return;
  const png = type === 'image/png' && code(0) === 0x89504e47 && code(4) === 0x0d0a1a0a;
  const webp = type === 'image/webp' && code(0) === 0x52494646 && code(8) === 0x57454250;
  if (!png && !webp) throw new ImageProblem('请选择 JPEG、PNG 或非动画 WebP 图片。');
  for (let i = png ? 8 : 12; i + 8 <= bytes.byteLength;) {
    const tag = code(png ? i + 4 : i);
    const size = view.getUint32(png ? i : i + 4, webp);
    if (png ? tag === 0x6163544c : tag === 0x414e494d || tag === 0x414e4d46 ||
        (tag === 0x56503858 && (view.getUint8(i + 8) & 2)))
      throw new ImageProblem('不支持动画图片，请选择静态照片。');
    i += png ? 12 + size : 8 + size + size % 2;
  }
}

export async function inspect(file) {
  if (file.size > 25 * 1024 * 1024) throw new ImageProblem("本地单图最多 25 MiB。");
  const bytes = await file.arrayBuffer();
  checkFormat(file.type, bytes);
  const dimensions = headerSize(new DataView(bytes), file.type);
  if (!dimensions || dimensions[0]*dimensions[1] > 25000000)
    throw new ImageProblem('本地单图最多 2500 万像素，请检查图片尺寸。');
  const bitmap = await createImageBitmap(file, {imageOrientation: 'from-image'});
  const {width, height} = bitmap;
  bitmap.close();
  if (width * height > 25000000)
    throw new ImageProblem('本地单图最多 2500 万像素。');
  if (!crypto.subtle) throw new ImageProblem('请通过 HTTPS 或 localhost 打开工作台以核对图片来源。');
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  const hash = Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, '0')).join('');
  return {file, hash, width, height};
}

export function rectangle(start, end, bounds, original) {
  for (const point of [start, end]) {
    if (point.x < bounds.left || point.y < bounds.top ||
        point.x > bounds.left + bounds.width || point.y > bounds.top + bounds.height)
      throw new ImageProblem('选区超出图片边界，请重新框选。');
  }
  const x = p => Math.round((p.x - bounds.left) * original.width / bounds.width);
  const y = p => Math.round((p.y - bounds.top) * original.height / bounds.height);
  const left = Math.min(x(start), x(end)), top = Math.min(y(start), y(end));
  const width = Math.abs(x(end) - x(start)), height = Math.abs(y(end) - y(start));
  validateArea({left, top, width, height}, original);
  return {left, top, width, height};
}

export function validateArea({left, top, width, height}, original) {
  if (![left, top, width, height].every(Number.isSafeInteger) || width <= 0 || height <= 0) throw new ImageProblem('请拖动选出非空矩形。');
  if (left < 0 || top < 0 || left + width > original.width || top + height > original.height)
    throw new ImageProblem('选区超出图片边界，请重新框选。');
}

// Inspect dimensions before allocating a decoded bitmap.
function headerSize(v, type) {
  if (type === 'image/png') return [v.getUint32(16),v.getUint32(20)];
  if (type === 'image/webp') {
    switch (v.getUint32(12)) {
      case 0x56503858: return [24,27].map(i => (v.getUint32(i,true)&0xffffff)+1);
      case 0x56503820: return [26,28].map(i => v.getUint16(i,true)&0x3fff);
      case 0x5650384c: return [0,14].map(i => ((v.getUint32(21,true)>>>i)&0x3fff)+1);
    }
    return null;
  }
  for (let i=2; i+9<v.byteLength;) {
    if (v.getUint8(i++) !== 255) break;
    while (v.getUint8(i) === 255) i++;
    const marker = v.getUint8(i++);
    if (marker === 0xda || marker === 0xd9) break;
    if (marker>=0xc0 && marker<=0xcf && ![0xc4,0xc8,0xcc].includes(marker))
      return [v.getUint16(i+5),v.getUint16(i+3)];
    const size = v.getUint16(i);
    if (size<2) break;
    i += size;
  }
}

export function uploadable({file,width,height}) {
  return file.size <= limit && width*height <= 20000000 && Math.max(width,height) <= 12000;
}

export const sizeText = file => (file.size/1048576).toFixed(2) + ' MiB';

// Recompress only the filtered IDAT stream, preserving pixel data and all other chunks.
async function optimize(blob) {
  if (!globalThis.CompressionStream || !globalThis.DecompressionStream) return blob;
  const chunks = [];
  let first, last;
  for (let i=8; i+12<=blob.size;) {
    const head = new DataView(await blob.slice(i,i+8).arrayBuffer());
    const end = i+12+head.getUint32(0);
    if (head.getUint32(4) === 0x49444154) {
      first ??= i;
      last = end;
      chunks.push(blob.slice(i+8,end-4));
    }
    i = end;
  }
  if (!chunks.length) return blob;
  const stream = new Blob(chunks).stream().pipeThrough(new DecompressionStream('deflate'))
    .pipeThrough(new CompressionStream('deflate'));
  const compressed = await new Response(stream).blob();
  if (compressed.size+12 >= last-first) return blob;
  const data = new Uint8Array(await new Blob(['IDAT',compressed]).arrayBuffer());
  const table = Uint32Array.from({length:256},(_,n) => {
    for (let i=0;i<8;i++) n = (n>>>1) ^ ((n&1) ? 0xedb88320 : 0);
    return n;
  });
  let crc = -1;
  for (const n of data) crc = table[(crc^n)&255] ^ (crc>>>8);
  const word = n => {
    const v = new DataView(new ArrayBuffer(4));
    v.setUint32(0,n);
    return v;
  };
  return new Blob([blob.slice(0,first),word(compressed.size),data,word(~crc),blob.slice(last)],{type:'image/png'});
}

export async function crop(original, area, jpeg=false) {
  validateArea(area,original);
  const {left,top,width,height} = area;
  if (width*height>20000000 || Math.max(width,height)>12000)
    throw new ImageProblem('请缩小至 2000 万像素以内，单边最多 12000 像素。');
  const bitmap = await createImageBitmap(original.file,{imageOrientation:'from-image'});
  const canvas = document.createElement('canvas');
  const type = jpeg ? 'image/jpeg' : 'image/png';
  let blob;
  try {
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (jpeg) {
      ctx.fillStyle = 'white';
      ctx.fillRect(0,0,width,height);
    }
    ctx.drawImage(bitmap,left,top,width,height,0,0,width,height);
    bitmap.close();
    blob = await new Promise(resolve => canvas.toBlob(resolve,type,jpeg ? 0.95 : undefined));
    if (!blob || blob.type !== type) throw new ImageProblem('图片导出失败，请重新框选。');
  } finally {
    bitmap.close();
    canvas.width = canvas.height = 0;
  }
  if (!jpeg && blob.size>limit) blob = await optimize(blob).catch(() => blob);
  const file = new File([blob],jpeg ? 'crop.jpg' : 'crop.png',{type});
  return file.size>limit ? {file,width,height} : inspect(file);
}

/**
 * Photos in the browser: their size read from the file, a smaller copy to upload, and a
 * photo that cannot be read here said in plain words.
 *
 * Every copy made here is upright (the EXIF orientation applied, as the server applies it when
 * it reads a photo), so corners given as 0..1 fractions of the upright photo stay true on it.
 */

/** What the page says when this browser cannot open a photo (HEIC outside Safari, a broken file). */
export const UNREADABLE_PHOTO = "This photo format can't be opened here. Take a JPEG, or choose another photo.";

/** The longest side the server keeps of a tile's photo (`tilequad.MAX_SCAN_SIDE`): more is only upload time. */
export const UPLOAD_SIDE = 4096;

/** A photo this browser cannot decode. */
export class UnreadablePhotoError extends Error {
  constructor() {
    super(UNREADABLE_PHOTO);
    this.name = "UnreadablePhotoError";
  }
}

export interface Size {
  width: number;
  height: number;
}

/** How much of a JPEG is read to find its size: the EXIF block and the frame header come first. */
const HEADER_BYTES = 512 * 1024;

/** The bytes of a blob (jsdom's Blob has no `arrayBuffer`, every browser's has). */
function readBytes(blob: Blob): Promise<ArrayBuffer> {
  if (typeof blob.arrayBuffer === "function") return blob.arrayBuffer();
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as ArrayBuffer);
    reader.onerror = () => reject(reader.error ?? new Error("The photo could not be read."));
    reader.readAsArrayBuffer(blob);
  });
}

/** The EXIF orientation (1-8) in an APP1 segment's payload, or null when it holds none. */
function exifOrientation(v: DataView, start: number, end: number): number | null {
  if (end > v.byteLength || start + 14 > end) return null;
  if (v.getUint32(start) !== 0x45786966 || v.getUint16(start + 4) !== 0) return null; // "Exif\0\0"
  const tiff = start + 6;
  const order = v.getUint16(tiff);
  if (order !== 0x4949 && order !== 0x4d4d) return null; // "II" little-endian, "MM" big-endian
  const little = order === 0x4949;
  const ifd = tiff + v.getUint32(tiff + 4, little);
  if (ifd + 2 > end) return null;
  const entries = v.getUint16(ifd, little);
  for (let i = 0; i < entries; i++) {
    const entry = ifd + 2 + i * 12;
    if (entry + 12 > end) return null;
    if (v.getUint16(entry, little) === 0x0112) {
      const o = v.getUint16(entry + 8, little);
      return o >= 1 && o <= 8 ? o : null;
    }
  }
  return null;
}

/** A JPEG's frame headers (SOF0-SOF15, except DHT C4, JPG C8 and DAC CC). */
const isFrameHeader = (m: number) => m >= 0xc0 && m <= 0xcf && m !== 0xc4 && m !== 0xc8 && m !== 0xcc;

/**
 * The upright size of a JPEG, from its header alone (nothing is decoded); null for anything else
 * or a header it cannot follow. Orientations 5-8 turn the picture on its side.
 */
export function jpegSize(bytes: ArrayBuffer): Size | null {
  const v = new DataView(bytes);
  if (v.byteLength < 4 || v.getUint16(0) !== 0xffd8) return null;
  let off = 2;
  let orientation = 1;
  while (off + 4 <= v.byteLength) {
    if (v.getUint8(off) !== 0xff) return null;
    const marker = v.getUint8(off + 1);
    if (marker === 0xff) {
      off += 1; // a fill byte
      continue;
    }
    if (marker === 0x01 || (marker >= 0xd0 && marker <= 0xd8)) {
      off += 2; // a marker with no length
      continue;
    }
    if (marker === 0xda || marker === 0xd9) return null; // the image data began with no frame header
    const length = v.getUint16(off + 2);
    if (length < 2) return null;
    if (marker === 0xe1) orientation = exifOrientation(v, off + 4, off + 2 + length) ?? orientation;
    if (isFrameHeader(marker)) {
      if (off + 9 > v.byteLength) return null;
      const height = v.getUint16(off + 5);
      const width = v.getUint16(off + 7);
      if (!width || !height) return null;
      return orientation >= 5 ? { width: height, height: width } : { width, height };
    }
    off += 2 + length;
  }
  return null;
}

/** The upright size of a photo when it is a JPEG whose header says it; null otherwise. */
export async function imageSize(blob: Blob): Promise<Size | null> {
  try {
    return jpegSize(await readBytes(blob.slice(0, HEADER_BYTES)));
  } catch {
    return null;
  }
}

/** The size that fits `maxSide` on the long side (never larger than the photo). */
function fitted(size: Size, maxSide: number): Size {
  const scale = Math.min(1, maxSide / Math.max(size.width, size.height));
  return { width: Math.max(1, Math.round(size.width * scale)), height: Math.max(1, Math.round(size.height * scale)) };
}

/** Whether two sizes have the same shape (a rounding apart). */
function sameShape(a: Size, b: Size): boolean {
  return Math.abs(a.width / a.height - b.width / b.height) <= 0.02 * (b.width / b.height);
}

/** A decoded photo, upright, ready to be drawn; `close` frees it. */
interface Decoded {
  image: CanvasImageSource;
  width: number;
  height: number;
  close: () => void;
}

const fromBitmap = (bmp: ImageBitmap): Decoded => ({
  image: bmp,
  width: bmp.width,
  height: bmp.height,
  close: () => bmp.close(),
});

/**
 * The photo decoded by `createImageBitmap`, shrunk while it is decoded where the browser can
 * (a 50 MP photo decoded at full size is ~200 MB, enough to end a low-end phone's tab).
 *
 * Engines read the resize and the EXIF turn in either order, so the shrunk bitmap's shape is
 * checked: a photo resized before it was turned comes out on its side, and is asked for the
 * other way round. An engine that ignores the resize gives the full photo, drawn smaller later.
 */
async function decodeBitmap(blob: Blob, maxSide: number): Promise<Decoded> {
  const size = await imageSize(blob);
  const target = size ? fitted(size, maxSide) : null;
  if (size && target && target.width < size.width) {
    for (const [w, h] of [[target.width, target.height], [target.height, target.width]]) {
      try {
        const bmp = await createImageBitmap(blob, {
          imageOrientation: "from-image",
          resizeWidth: w,
          resizeHeight: h,
          resizeQuality: "high",
        });
        if (sameShape(bmp, target)) return fromBitmap(bmp);
        bmp.close();
      } catch {
        break; // the resize options are not taken here: decode it whole
      }
    }
  }
  return fromBitmap(await createImageBitmap(blob, { imageOrientation: "from-image" }));
}

/** The photo decoded by an <img> (it applies the EXIF turn too): for engines whose
 *  `createImageBitmap` is missing or refuses the photo. */
async function decodeImg(blob: Blob): Promise<Decoded> {
  const img = new Image();
  // without decode() (jsdom) an <img> may never say whether it loaded: nothing to wait for
  if (typeof img.decode !== "function") throw new UnreadablePhotoError();
  const url = URL.createObjectURL(blob);
  img.src = url;
  try {
    await img.decode();
  } catch {
    URL.revokeObjectURL(url);
    throw new UnreadablePhotoError();
  }
  if (!img.naturalWidth || !img.naturalHeight) {
    URL.revokeObjectURL(url);
    throw new UnreadablePhotoError();
  }
  return { image: img, width: img.naturalWidth, height: img.naturalHeight, close: () => URL.revokeObjectURL(url) };
}

/** The photo, upright, as small as the browser can decode it within `maxSide`. */
async function decode(blob: Blob, maxSide: number): Promise<Decoded> {
  if (typeof createImageBitmap === "function") {
    try {
      return await decodeBitmap(blob, maxSide);
    } catch {
      // an older engine (no options), or a format it cannot read (HEIC outside Safari): the <img>
    }
  }
  return decodeImg(blob);
}

/**
 * Shrink a photo so uploads stay small; applies EXIF orientation. Returns JPEG.
 * A photo this browser cannot open fails with `UnreadablePhotoError` (its message is the sentence to show).
 */
export async function downscaleImage(file: Blob, maxSide = 1600, quality = 0.9): Promise<Blob> {
  const pic = await decode(file, maxSide);
  const { width: w, height: h } = fitted(pic, maxSide);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) {
    pic.close();
    throw new Error("Canvas is not available");
  }
  ctx.drawImage(pic.image, 0, 0, w, h);
  pic.close();
  return new Promise((resolve, reject) =>
    canvas.toBlob((b) => (b ? resolve(b) : reject(new Error("Could not encode image"))), "image/jpeg", quality),
  );
}

/** The photo types the server reads as they are. */
export const SERVER_READS = new Set(["image/jpeg", "image/png", "image/webp"]);

/**
 * A tile's photo as it is uploaded: the original when it is a JPEG within `UPLOAD_SIDE` (nothing
 * lost, the server applies its EXIF turn as the corners assume), else an upright JPEG copy at
 * `UPLOAD_SIDE`, high quality, under the original's name. A JPEG, PNG or WebP the browser cannot
 * shrink is sent as it is (the server says what it makes of it); any other photo it cannot open
 * fails with `UnreadablePhotoError`, whose message is the sentence to show.
 */
export async function shrinkForUpload(file: File, maxSide = UPLOAD_SIDE): Promise<File> {
  const size = await imageSize(file);
  if (size && Math.max(size.width, size.height) <= maxSide && SERVER_READS.has(file.type)) return file;
  try {
    const blob = await downscaleImage(file, maxSide, 0.92);
    return new File([blob], `${file.name.replace(/\.[^.]+$/, "") || "tile"}.jpg`, { type: "image/jpeg" });
  } catch {
    if (SERVER_READS.has(file.type)) return file;
    throw new UnreadablePhotoError();
  }
}

/**
 * Load an image; resolves true when it loaded, false when it did not.
 *
 * The result of a compose is shown only if its image really loads: a URL that
 * 404s must not become the result (the customer would get a broken picture and
 * a Download button that saves it).
 */
export function preloadImage(url: string): Promise<boolean> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve(true);
    img.onerror = () => resolve(false);
    img.src = url;
  });
}

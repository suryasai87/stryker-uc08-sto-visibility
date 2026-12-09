import { vi } from "vitest";

/** jsdom cannot decode images or rasterise: a fake Image that "loads" and a 2D context that records the draw.
 *  Returns a restore() that puts the original canvas methods back. */
export function fakeRaster(blobs: (Blob | null)[] = []) {
  class FakeImage {
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    decoding = "";
    set src(_v: string) { setTimeout(() => this.onload?.(), 0); }
  }
  vi.stubGlobal("Image", FakeImage);
  const sizes: [number, number][] = [];
  const ctx = { drawImage: () => {}, imageSmoothingQuality: "" };
  const proto = HTMLCanvasElement.prototype as unknown as Record<string, unknown>;
  const original = { getContext: proto.getContext, toBlob: proto.toBlob };
  proto.getContext = function (this: HTMLCanvasElement) {
    sizes.push([this.width, this.height]);
    return ctx as unknown as CanvasRenderingContext2D;
  };
  let i = 0;
  proto.toBlob = (cb: BlobCallback) => {
    const next = i < blobs.length ? blobs[i] : new Blob(["\x89PNG"], { type: "image/png" });
    i += 1;
    cb(next);
  };
  const restore = () => {
    proto.getContext = original.getContext;
    proto.toBlob = original.toBlob;
    vi.unstubAllGlobals();
  };
  return { ctx, sizes, restore };
}

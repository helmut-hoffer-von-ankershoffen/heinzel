import { afterEach, describe, expect, it, vi } from "vitest";
import { preparePicture } from "./picture";

const heic = () => new File(["a photo"], "IMG_1.HEIC", { type: "image/heic" });

/** A browser that reads the photo and draws every dot in this shade. */
function browser(shade: number) {
  vi.stubGlobal("createImageBitmap", async () => ({ width: 40, height: 30, close: () => {} }));
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
    fillRect: () => {},
    drawImage: () => {},
    getImageData: () => ({ data: new Uint8ClampedArray(40 * 30 * 4).fill(255).map((_, at) => (at % 4 ? 255 : shade)) }),
  } as unknown as null);
  vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockReturnValue("data:image/jpeg;base64,AA==");
  vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((done) =>
    done(new Blob(["jpeg"], { type: "image/jpeg" })),
  );
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("a HEIC photo", () => {
  it("goes to hz as a JPEG where the browser can read it", async () => {
    browser(90);
    const ready = await preparePicture(heic(), () => {});
    expect(ready.name).toBe("IMG_1.jpg");
    expect(ready.file.type).toBe("image/jpeg");
  });

  it("goes as it is when it came out white, so that hz says what to do", async () => {
    browser(255);
    const small = vi.fn();
    const file = heic();
    expect(await preparePicture(file, small)).toEqual({ file, name: "IMG_1.HEIC", shown: "" });
    expect(small).not.toHaveBeenCalled();
  });

  it("goes as it is where the browser can't read it", async () => {
    vi.stubGlobal("createImageBitmap", async () => {
      throw new DOMException("The source image could not be decoded.");
    });
    const file = heic();
    expect((await preparePicture(file, () => {})).file).toBe(file);
  });
});

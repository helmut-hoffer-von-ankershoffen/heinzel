import { afterEach, expect, it, vi } from "vitest";
import { cropAround, pageAsSvg } from "./picture";

afterEach(() => {
  document.body.innerHTML = "";
  document.head.querySelector("style.test")?.remove();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const view = { width: 1000, height: 800 };
const read = async () => new DOMParser().parseFromString(await pageAsSvg(view), "image/svg+xml");

it("holds nothing private, neither as text nor as an attribute", async () => {
  document.body.innerHTML = `
    <input type="password" value="s3cret-1" placeholder="s3cret-2" title="s3cret-3">
    <input autocomplete="one-time-code" value="s3cret-4">
    <div data-private aria-label="s3cret-5"><b>s3cret-6</b><img alt="s3cret-7" src="/s3cret-8.png"></div>
    <input class="open" value="old"><textarea>old</textarea>`;
  for (const field of document.querySelectorAll<HTMLInputElement>("input")) field.value += "-typed";
  const text = await pageAsSvg(view);
  expect(text).not.toContain("s3cret");
  expect(text).toContain("old-typed");
});

it("shows what was typed, ticked and chosen, and leaves out scripts and its own picker", async () => {
  document.body.innerHTML = `<textarea></textarea><input type="checkbox"><select><option>a<option>b</select>
    <script>void 0</script><div data-point="picker">Click what should be different.</div><p>Bell\u0007 and more</p>`;
  const [area, box, choice] = document.querySelectorAll<HTMLElement>("textarea, input, select");
  Object.assign(area ?? {}, { value: "typed <b>" });
  Object.assign(box ?? {}, { checked: true });
  Object.assign(choice ?? {}, { selectedIndex: 1 });
  const svg = await read();
  expect(svg.querySelector("parsererror")).toBeNull();
  expect(svg.querySelector("textarea")?.textContent).toBe("typed <b>");
  expect(svg.querySelector("input")?.hasAttribute("checked")).toBe(true);
  expect([...svg.querySelectorAll("option")].map((option) => option.hasAttribute("selected"))).toEqual([false, true]);
  expect(svg.querySelector("script, [data-point]")).toBeNull();
  expect(svg.querySelector("p")?.textContent).toBe("Bell and more");
  expect(document.querySelector("[data-point]")).not.toBeNull(); // the page itself is only read
});

it("fetches a picture of its own and none from elsewhere", async () => {
  const fetched = vi.fn(async (_address: string) => ({
    ok: true,
    blob: async () => new Blob(["x"], { type: "image/png" }),
  }));
  vi.stubGlobal("fetch", fetched);
  document.body.innerHTML = `<img class="own" src="/gnome.png"><img class="other" src="https://tracker.example/p.gif">
    <img class="later" loading="lazy" src="/below.png">`;
  // jsdom loads no picture; these two are on screen, the third is still far below it.
  for (const image of document.querySelectorAll(".own, .other"))
    Object.defineProperties(image, { complete: { value: true }, naturalWidth: { value: 40 } });
  const svg = await read();
  expect(fetched.mock.calls.map(([address]) => new URL(address).pathname)).toEqual(["/gnome.png"]);
  expect(svg.querySelector(".own")?.getAttribute("src")).toMatch(/^data:image\/png/);
  expect(svg.querySelector(".other")?.getAttribute("src")).toBe("data:,");
  expect(svg.querySelector(".later")?.getAttribute("src")).toBe("data:,");
});

it("draws what a canvas shows, and never a private one", async () => {
  vi.spyOn(HTMLCanvasElement.prototype, "toDataURL").mockImplementation(function (this: HTMLCanvasElement) {
    return `data:image/png;base64,${this.id}`;
  });
  document.body.innerHTML = `<canvas id="chart"></canvas><canvas id="s3cret" data-private></canvas>`;
  const text = await pageAsSvg(view);
  expect(text).toContain("base64,chart");
  expect(text).not.toContain("base64,s3cret");
  expect((await read()).querySelector<HTMLElement>("canvas")?.getAttribute("style")).toContain("rgb(0, 0, 0)");
});

it("shows the lines that were on screen, not the first ones, of a scrolled box and a scrolled field", async () => {
  document.body.innerHTML = `<pre>first\nlast<b>in the line</b><i style="display:block">below</i></pre>
    <textarea class="scrolled"></textarea><textarea class="still">as it is</textarea>`;
  const [box, field] = document.querySelectorAll<HTMLElement>("pre, .scrolled");
  Object.assign(box ?? {}, { scrollTop: 40, scrollLeft: 5 });
  Object.assign(field ?? {}, { value: "one\ntwo", scrollTop: 30 });
  const svg = await read();
  const style = (selector: string) => svg.querySelector(selector)?.getAttribute("style") ?? "";
  expect(svg.querySelector("pre > point-words")?.textContent).toBe("first\nlast");
  for (const inLine of ["pre > point-words", "pre > b"])
    expect(style(inLine)).toMatch(/position: relative !important; left: -5px !important; top: -40px !important/);
  expect(style("pre > i")).toContain("translate: -5px -40px");
  expect(svg.querySelector("textarea.scrolled")).toBeNull();
  expect(svg.querySelector("point-field > point-words")?.textContent).toBe("one\ntwo");
  expect(style("point-field > point-words")).toContain("0px -30px");
  expect(style("point-field")).toContain("overflow: hidden");
  expect(svg.querySelector("textarea.still")?.textContent).toBe("as it is");
});

it("shows the terminal only when it is what was pointed at", async () => {
  document.body.innerHTML = `<main><h1>Today</h1><section aria-label="Terminal"><button>New tab</button>
    <div data-private-beside=""><p>export KEY=s3cret</p></div></section></main>`;
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 100, 100));
  const seen = async (selector: string) => {
    const text = await pageAsSvg(view, document.querySelector(selector));
    return text.includes("s3cret");
  };
  expect(await seen("p")).toBe(true);
  expect(await seen("section")).toBe(true);
  expect(await seen("button")).toBe(false);
  expect(await seen("main")).toBe(false);
  expect((await pageAsSvg(view)).includes("s3cret")).toBe(false);
});

it("cuts out the element with some room, never less than a readable piece and never past the window", () => {
  expect(cropAround({ left: 100, top: 100, right: 700, bottom: 500 }, view)).toEqual({
    left: 72,
    top: 72,
    width: 656,
    height: 456,
  });
  const corner = cropAround({ left: 980, top: 0, right: 1000, bottom: 20 }, view);
  expect(corner).toEqual({ left: 640, top: 0, width: 360, height: 200 });
  const taller = cropAround({ left: -50, top: -900, right: 2000, bottom: 4000 }, view);
  expect(taller).toEqual({ left: 0, top: 0, width: 1000, height: 800 });
  expect(cropAround({ left: 10, top: 10, right: 20, bottom: 20 }, { width: 320, height: 150 })).toEqual({
    left: 0,
    top: 0,
    width: 320,
    height: 150,
  });
});

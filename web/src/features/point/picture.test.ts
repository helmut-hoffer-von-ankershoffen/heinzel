import { afterEach, expect, it, vi } from "vitest";
import { cropAround, pageAsSvg } from "./picture";

afterEach(() => {
  document.body.innerHTML = "";
  document.head.querySelector("style.test")?.remove();
  vi.unstubAllGlobals();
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
  document.body.innerHTML = `<img class="own" src="/gnome.png"><img class="other" src="https://tracker.example/p.gif">`;
  const svg = await read();
  expect(fetched.mock.calls.map(([address]) => new URL(address).pathname)).toEqual(["/gnome.png"]);
  expect(svg.querySelector(".own")?.getAttribute("src")).toMatch(/^data:image\/png/);
  expect(svg.querySelector(".other")?.getAttribute("src")).toBe("data:,");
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

// The drawing itself, as the worker does it: Mermaid needs no page for it.
import { expect, it } from "vitest";
import { block, ENGLISH, GERMAN } from "@/test/diagramKinds";
import type { Look } from "./look";
import type { Rgb } from "./paint";
import { type Drawn, inert, LIMITS, render } from "./render";

const LOOK: Look = {
  ...{ ground: "#fffdf8", ink: "#263b32", quiet: "#56675e", soft: "#eee8db", line: "#d8ddd3", accent: "#a64028" },
  ...{ first: "#a64028", second: "#2a78a8", third: "#b07c10", fourth: "#6a4fa3", fifth: "#1f9a5c" },
  dark: false,
};
const colour = (said: string): Rgb =>
  [1, 3, 5].map((at) => Number.parseInt(said.slice(at, at + 2), 16)) as unknown as Rgb;
const draw = (text: string, width = 720, look = LOOK) => render({ text, look, width }, colour);
const good = async (text: string, width?: number, look?: Look) => {
  const done = await draw(text, width, look);
  if (!("svg" in done)) throw new Error(JSON.stringify(done));
  return done as Drawn;
};

const kinds = [...Object.entries(ENGLISH), ...Object.entries(GERMAN)] as [string, string][];
it.each(kinds)("draws %s", async (_, text) => {
  const { svg, width, height } = await good(text);
  expect(svg).toMatch(new RegExp(`^<svg[^>]* width="${width}" height="${height}"`));
  expect(svg).not.toMatch(/<(?:script|style|foreignObject|image|a)\b|https?:(?!\/\/www\.w3\.org)/);
  expect(block(text)).toContain("```mermaid");
});

it("takes nothing that runs, loads or leads anywhere, and no order about itself", async () => {
  const plain = "flowchart TD\n  A[one] --> B[two]";
  const orders = `%%{init: {"securityLevel":"loose","theme":"forest","flowchart":{"theme":"forest"},"themeCSS":"*{fill:red}",
    "htmlLabels":true,"themeVariables":{"primaryColor":"#f00"},"fontFamily":"Evil"}}%%\n${plain}`;
  expect((await good(orders)).svg).toBe((await good(plain)).svg);
  const { svg } = await good(
    `${plain}\n  C["<img src=x onerror=hurt()>"]\n  click A "https://evil.invalid" _blank\n  click B "/settings"\n  click C hurt`,
  );
  expect(svg).not.toMatch(/<a\b|<img|evil|\/settings/);
  expect(svg).toContain("&lt;img");
});

it("refuses a picture in which anything could run or load, whoever made it", () => {
  const svg = (inside: string) => `<svg xmlns="http://www.w3.org/2000/svg" width="100%">${inside}</svg>`;
  for (const bad of [
    "<script>1</script>",
    "<foreignObject></foreignObject>",
    '<image href="data:image/png;base64,x"/>',
    '<g onload="x()"/>',
    '<rect fill="url(https://evil.invalid/a)"/>',
    '<use href="#a"/>',
    '<rect style="fill:\\75rl(https://evil.invalid/a)"/>',
    '<rect fill="u&#114;l(https://evil.invalid/a)"/>',
    '<rect style="mask:image-set(&quot;https://evil.invalid/a&quot; 1x)"/>',
    "<style>@import 'x'</style>",
  ])
    expect(inert(svg(bad), 1, 1), bad).toBeNull();
  expect(inert(svg('<a href="/x"><path marker-end="url(#m)"/></a>'), 3, 4)).toBe(
    '<svg xmlns="http://www.w3.org/2000/svg" width="3" height="4"><path marker-end="url(#m)"/></svg>',
  );
});

it("says why there is no drawing, with the line", async () => {
  const wrong = await draw("flowchart TD\n  A[Offen --> B");
  expect(wrong).toMatchObject({ why: "wrong", line: 2, said: expect.stringMatching(/^[^`]+$/) });
  expect(await draw("Dear Ada,\nthank you")).toEqual({ why: "kind" });
  expect(await draw(`flowchart TD\n${"A --> B\n".repeat(LIMITS.maxSourceLength)}`)).toEqual({ why: "much" });
  const many = Array.from({ length: 60 }, (_, at) => `a${at}`).join(" & ");
  expect(await draw(`flowchart TD\n${many} --> ${many}`)).toEqual({ why: "much" });
  expect(await draw(`flowchart TD\n${"subgraph x\n".repeat(40)}A\n${"end\n".repeat(40)}`)).toEqual({ why: "much" });
});

it("gives a reader the diagram's own words, and a phone a diagram that goes down instead of across", async () => {
  const wide = await good(ENGLISH.flowchart);
  expect(wide).toMatchObject({
    title: "How an invoice is paid",
    about: "Small ones at once, large ones after a yes",
  });
  const narrow = await good(ENGLISH.flowchart, 320);
  expect(wide.width).toBeGreaterThan(wide.height);
  expect(narrow.width).toBeLessThan(narrow.height);
});

it("wears the theme's colours", async () => {
  const dark = await good(ENGLISH.state, 720, { ...LOOK, soft: "#34463b", dark: true });
  expect(dark.svg).toContain("#34463b");
  expect((await good(ENGLISH.state)).svg).toContain("#eee8db");
  const grouped = await good(GERMAN.state, 720, { ...LOOK, dark: true });
  expect(grouped.svg).not.toContain("#16141f"); // Mermaid's own ground of a group in the dark
});

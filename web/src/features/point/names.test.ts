import { afterEach, expect, it, vi } from "vitest";
import { besideOf, firstIn, nameOf, ownName, pageName, sortOf, stopsFrom } from "./names";

/** jsdom draws nothing: every element gets a box, smaller the deeper it is, unless it says `data-box`. */
function page(html: string): void {
  document.body.innerHTML = html;
  vi.spyOn(Element.prototype, "getBoundingClientRect").mockImplementation(function (this: Element) {
    let depth = 0;
    for (let at = this.parentElement; at; at = at.parentElement) depth += 1;
    const [width = 1000 - depth * 20, height = 800 - depth * 20] = (this.getAttribute("data-box") ?? "")
      .split("x")
      .filter(Boolean)
      .map(Number);
    return DOMRect.fromRect({ x: depth * 10, y: depth * 10, width, height });
  });
}
const at = (selector: string): Element => {
  const found = document.querySelector(selector);
  if (!found) throw new Error(`no ${selector}`);
  return found;
};

afterEach(() => {
  vi.restoreAllMocks();
  document.body.innerHTML = "";
  window.history.replaceState(null, "", "/");
});

it("says what a screen reader says first", () => {
  page(`<span id="who">Next <b>meeting</b></span>
    <button aria-labelledby="who" aria-label="Second" title="Third">Fourth</button>
    <a href="/x" aria-label="Open the week">W</a>
    <label for="f">Your name</label><input id="f" placeholder="Mira">
    <input class="alone" placeholder="Search">
    <img alt="A gnome"><p class="css-1x2y">Plain words</p><div class="box"><i></i></div>`);
  expect(ownName(at("button"))).toBe("Next meeting");
  expect(ownName(at("a"))).toBe("Open the week");
  expect(ownName(at("#f"))).toBe("Your name");
  expect(ownName(at(".alone"))).toBe("Search");
  expect(ownName(at("img"))).toBe("A gnome");
  expect(ownName(at("p"))).toBe("Plain words");
  expect(ownName(at(".box"))).toBe("");
});

it("names a card by its own title, and a list never by its first card", () => {
  page(`<section><h2>Today</h2><ul><li class="card"><h3>Doctor: 3 checks</h3>
    <fieldset data-pane-actions aria-label="Actions"><button>Open</button></fieldset></li></ul></section>`);
  expect(ownName(at(".card"))).toBe("Doctor: 3 checks");
  expect(ownName(at("ul"))).toBe("");
  expect(ownName(at("section"))).toBe("Today");
  expect(nameOf(at("button"))).toBe("Open (in Doctor: 3 checks)");
  expect(stopsFrom(at("button")).map((stop) => stop.tagName)).toEqual(["BUTTON", "LI", "SECTION"]);
});

it("takes a control whole, passes over boxes without a name and one of two on the same place", () => {
  page(`<main id="content"><h1>Today</h1><div><button><svg></svg><span>Join</span></button></div>
    <p class="outer" data-box="300x40" title="Outer">x</p></main>`);
  expect(stopsFrom(at("button span"))[0]).toBe(at("button"));
  expect(stopsFrom(at("button")).map((stop) => stop.tagName)).toEqual(["BUTTON", "MAIN"]);
});

it("offers the page itself where nothing has a name", () => {
  page(`<div id="content"><div class="empty"></div></div>`);
  expect(stopsFrom(at(".empty"))).toEqual([at("#content")]);
});

it("never says what a private part holds", () => {
  page(`<section aria-label="Sign in"><input type="password" aria-label="Password" value="s3cret">
    <p data-private>token <b>abc-123</b></p><p class="around">Your code: <span data-private>987</span></p></section>`);
  expect(ownName(at("input"))).toBe("Private field");
  expect(ownName(at("b"))).toBe("Private field");
  expect(stopsFrom(at("b"))[0]).toBe(at("[data-private]"));
  expect(ownName(at(".around"))).toBe("Your code:");
  page(`<b id="code" data-private>987</b><label data-private for="f">654</label><input id="f">
    <button aria-labelledby="code">Copy</button>`);
  expect(ownName(at("button"))).toBe("Copy");
  expect(ownName(at("#f"))).toBe("");
});

it("names the page as the top bar does, and never by its address or what is on it", () => {
  window.history.replaceState(null, "", "/heinzel/0191-7f3a?settings=look&q=secret#token=abc");
  page(`<div data-page-name="Heinzelmännchen"></div><main id="content"><h1>Mira's salary</h1></main>`);
  expect(pageName()).toBe("Heinzelmännchen");
  page(`<div data-page-name=""></div><main id="content"><h1>Mira's salary</h1></main>`);
  expect(pageName()).toBe("Heinzel");
  expect(nameOf(document.body)).toBe("Heinzel");
});

it("calls each thing what a person calls it", () => {
  page(`<button>Join</button><a href="/x">Week</a><input aria-label="Name"><p data-private>1</p><img alt="A gnome">
    <ul><li><h3>Doctor</h3></li></ul><dialog open aria-label="About">x</dialog><h2>Title</h2><p class="words">Words</p>
    <section aria-label="Terminal"></section>`);
  const sorts = "button, a, input, [data-private], img, li, dialog, h2, .words, section";
  expect([...document.querySelectorAll(sorts)].map(sortOf)).toEqual([
    "button",
    "link",
    "field",
    "field",
    "picture",
    "card",
    "dialog",
    "text",
    "text",
    "part",
  ]);
});

it("goes with the keys to what stands beside and inside, over boxes without a name", () => {
  page(`<nav aria-label="Pages"><a href="/a">A</a></nav>
    <main><h1>Today</h1><div><section aria-label="One"><button>Join</button><button>Leave</button></section></div>
      <div inert><button>Gone</button></div><div aria-hidden="true"><button>Hidden</button></div>
      <section aria-label="Two"><button><span title="Never alone">Open</span></button></section></main>`);
  const main = at("main");
  const [one, two] = [at("[aria-label=One]"), at("[aria-label=Two]")];
  expect(besideOf(one, main, 1)).toBe(two);
  expect(besideOf(two, main, 1)).toBeNull();
  expect(besideOf(two, main, -1)).toBe(one);
  expect(besideOf(one, main, -1)).toBe(at("h1"));
  expect(besideOf(main, document.body, -1)).toBe(at("nav"));
  expect(firstIn(one)?.textContent).toBe("Join");
  expect(besideOf(firstIn(one) as Element, one, 1)?.textContent).toBe("Leave");
  expect(firstIn(at("[aria-label=Two] button"))).toBeNull();
});

it("cuts a long name", () => {
  page(`<p>${"word ".repeat(40)}</p>`);
  expect(ownName(at("p"))).toHaveLength(60);
  expect(ownName(at("p")).endsWith("…")).toBe(true);
});

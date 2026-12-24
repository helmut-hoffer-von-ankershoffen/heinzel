import { afterEach, expect, it, vi } from "vitest";
import { nameOf, ownName, pageName, stopsFrom } from "./names";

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
  expect(nameOf(at("button"))).toBe("Doctor: 3 checks: Open");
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
});

it("names the page by its title and only by what names a screen in its address", () => {
  page(`<main id="content"><h1>Mira's week</h1></main>`);
  window.history.replaceState(null, "", "/calendar?settings=look&q=secret#token=abc");
  expect(pageName()).toBe("Mira's week (/calendar?settings=look)");
  document.body.innerHTML = "";
  expect(pageName()).toBe("/calendar?settings=look");
});

it("cuts a long name", () => {
  page(`<p>${"word ".repeat(40)}</p>`);
  expect(ownName(at("p"))).toHaveLength(60);
  expect(ownName(at("p")).endsWith("…")).toBe(true);
});

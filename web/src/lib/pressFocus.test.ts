import { fireEvent } from "@testing-library/react";
import { afterEach, beforeEach, expect, it } from "vitest";
import { focusPressedButtons } from "./pressFocus";

// fireEvent focuses nothing on a press, as WebKit; user-event does, as Chromium.
let stop: () => void;
beforeEach(() => {
  stop = focusPressedButtons();
});
afterEach(() => {
  stop();
  document.body.replaceChildren();
});

function show(html: string) {
  document.body.innerHTML = html;
  return (id: string) => document.getElementById(id) as HTMLElement;
}
const press = (element: HTMLElement) => {
  fireEvent.mouseDown(element);
  fireEvent.mouseUp(element);
  fireEvent.click(element);
};

it("gives a pressed button the focus before the app hears of the press", () => {
  const get = show('<button id="save"><i id="icon"></i></button>');
  let then: Element | null = null;
  get("save").addEventListener("click", () => {
    then = document.activeElement;
  });
  press(get("icon"));
  expect(then).toBe(get("save"));
});

it("takes it from a pane around the button, but not from a field someone is typing in", () => {
  const get = show('<div id="pane" tabindex="-1"><button id="in">In</button></div><input id="field" />');
  get("pane").focus();
  press(get("in"));
  expect(get("in")).toHaveFocus();
  get("field").focus();
  press(get("in"));
  expect(get("field")).toHaveFocus();
});

it("leaves it where it was when the button refuses it, and gives it to the next one", () => {
  const get = show('<button id="quiet">Quiet</button><button id="next">Next</button>');
  get("quiet").addEventListener("mousedown", (event) => event.preventDefault());
  press(get("quiet"));
  expect(document.body).toHaveFocus();
  press(get("next"));
  expect(get("next")).toHaveFocus();
});

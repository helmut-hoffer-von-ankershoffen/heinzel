import { afterEach, expect, it } from "vitest";
import { keepFocus } from "./keepFocus";

const frame = () => new Promise((done) => requestAnimationFrame(done));
const button = () => document.body.appendChild(document.createElement("button"));

afterEach(() => document.body.replaceChildren());

it("takes the focus to the first place that is still there, also when its button goes a few frames late", async () => {
  const [gone, late, next] = [button(), button(), button()];
  gone.remove();
  late.focus();
  keepFocus(gone, null, next);
  await frame();
  await frame();
  expect(late).toHaveFocus();
  late.remove();
  await frame();
  await frame();
  expect(next).toHaveFocus();
});

it("leaves the focus where the person has put it meanwhile", async () => {
  const [other, place] = [button(), button()];
  other.focus();
  keepFocus(place);
  for (let i = 0; i < 12; i++) await frame();
  other.remove();
  await frame();
  await frame();
  expect(place).not.toHaveFocus();
});

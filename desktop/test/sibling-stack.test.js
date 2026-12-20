import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test from "node:test";
import { siblingStack } from "../src/sibling-stack.js";

function windowMock() {
  const children = [];
  let destroyed = false;
  const window = Object.assign(new EventEmitter(), {
    isDestroyed: () => destroyed,
    contentView: {
      addChildView(view) {
        const index = children.indexOf(view);
        if (index >= 0) children.splice(index, 1);
        children.push(view);
      },
      removeChildView(view) {
        const index = children.indexOf(view);
        if (index >= 0) children.splice(index, 1);
      },
    },
    destroy() {
      destroyed = true;
      Object.defineProperty(window, "contentView", { get() { throw new Error("Destroyed"); } });
      window.emit("closed");
    },
  });
  return { window, children, stack: siblingStack(window) };
}

for (const order of [ ["browser", "media", "chrome"], ["chrome", "media", "browser"],
  ["media", "browser", "chrome"], ["browser", "chrome", "media"],
  ["chrome", "browser", "media"], ["media", "chrome", "browser"] ]) {
  test(`sibling order is independent of creation: ${order}`, () => {
    const { stack, children } = windowMock();
    for (const role of order) stack.attach(role, role);
    assert.deepEqual(children, ["browser", "media", "chrome"]);
    stack.attach("browser2", "browser");
    stack.attach("media2", "media");
    assert.deepEqual(children, ["browser", "browser2", "media", "media2", "chrome"]);
    stack.release("browser");
    stack.release("browser");
    stack.attach("browser", "browser");
    assert.deepEqual(children, ["browser2", "browser", "media", "media2", "chrome"]);
    stack.release("media");
    stack.attach("media", "media");
    assert.deepEqual(children, ["browser2", "browser", "media2", "media", "chrome"]);
  });
}

test("window isolation, duplicate attachment, validation and destroyed cleanup", () => {
  const a = windowMock(), b = windowMock();
  assert.equal(siblingStack(a.window), a.stack);
  a.stack.attach("view", "media");
  a.stack.attach("view", "media");
  assert.deepEqual(a.children, ["view"]);
  assert.deepEqual(b.children, []);
  assert.throws(() => a.stack.attach("view", "chrome"));
  assert.throws(() => a.stack.attach("other", "untrusted"));
  a.window.destroy();
  a.stack.release("view");
  assert.throws(() => a.stack.attach("new", "browser"));
  b.stack.attach("view", "browser");
  assert.deepEqual(b.children, ["view"]);
});

test("floating local coverage sits above all browsers and below the persistent media guest", () => {
  const { stack, children } = windowMock();
  stack.attach("media", "media");
  stack.attach("controls", "chrome");
  stack.attach("guest", "browser");
  const rect = { x: 8, y: 12, width: 320, height: 330 };
  const observations = [];
  const stop = stack.observeCover(() => observations.push(stack.covers(rect)));
  stack.playerCover("controls", rect);
  stack.attach("new-tab", "browser");
  assert.deepEqual(children, ["guest", "new-tab", "controls", "media"]);
  assert.equal(stack.covers({ ...rect, width: 321 }), false);
  stack.playerCover("controls", null);
  assert.deepEqual(children, ["guest", "new-tab", "media", "controls"]);
  assert.deepEqual(observations, [true, false]);
  stop();
});

test("retiring earlier player chrome preserves its replacement's coverage", () => {
  const { stack } = windowMock();
  const rect = { x: 2, y: 8, width: 9, height: 8 };
  stack.attach("stream", "chrome");
  stack.attach("album", "chrome");
  stack.playerCover("stream", rect);
  stack.playerCover("album", rect);
  stack.playerCover("stream", null);
  stack.release("stream");
  assert(stack.covers(rect));
  stack.release("album");
  assert.equal(stack.covers(rect), false);
});

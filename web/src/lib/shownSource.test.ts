import { describe, expect, it } from "vitest";

import { shownSource } from "./shownSource";

describe("shownSource", () => {
  it("shows only the last folder of a path on this machine, with its subdirectory and commit", () => {
    const path = "/Users/example/Code/heinzel-clock";
    expect(shownSource(path)).toBe("…/heinzel-clock");
    expect(shownSource(`${path} (commit 0123456)`)).toBe("…/heinzel-clock (commit 0123456)");
    expect(shownSource("/tmp/example/a b/#subdirectory=plugins/heinzel-clock (commit 0123456)")).toBe(
      "…/a b#subdirectory=plugins/heinzel-clock (commit 0123456)",
    );
    expect(shownSource("git+file:///home/example/heinzel-clock")).toBe("…/heinzel-clock");
    expect(shownSource("~/heinzel-clock")).toBe("…/heinzel-clock");
  });

  it("leaves a remote source as it is, without the git+ prefix", () => {
    expect(shownSource("git+ssh://example.test/acme-example/fork")).toBe("ssh://example.test/acme-example/fork");
  });
});

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { legendWords, readable } from "@/components/activityView";
import { expectAccessible } from "@/test/render";
import { FittedName, fitted, shorterForms } from "./FittedName";

// One character is one unit wide: what fits is easy to say.
const chars = (text: string) => text.length;

describe("shorterForms", () => {
  it("drops a dotted name's middle first and keeps its last segment", () => {
    expect(shorterForms("hz modules.system.daemon")).toEqual(["hz …system.daemon", "hz …daemon"]);
    expect(shorterForms("system.state:publish")).toEqual(["…state:publish"]);
  });

  it("has no shorter form for a name without dots or with an empty segment", () => {
    expect(shorterForms("Calendar reminders")).toEqual([]);
    expect(shorterForms("2 others")).toEqual([]);
    expect(shorterForms("v1..2")).toEqual([]);
  });
});

describe("fitted", () => {
  const forms = ["hz modules.system.daemon", ...shorterForms("hz modules.system.daemon")];

  it("keeps the whole name whenever it fits", () => {
    expect(fitted(forms, 24, chars)).toBe("hz modules.system.daemon");
    expect(fitted(forms, 200, chars)).toBe("hz modules.system.daemon");
  });

  it("shortens in the middle only as far as the room needs", () => {
    expect(fitted(forms, 20, chars)).toBe("hz …system.daemon");
    expect(fitted(forms, 10, chars)).toBe("hz …daemon");
  });

  it("falls back to the shortest form, which CSS ends in an ellipsis", () => {
    expect(fitted(forms, 4, chars)).toBe("hz …daemon");
    expect(fitted(["Calendar reminders"], 4, chars)).toBe("Calendar reminders");
  });
});

describe("FittedName", () => {
  it("shows the whole name with a tooltip when nothing can be measured", async () => {
    const { container } = render(<FittedName text="hz modules.system.daemon" />);
    const name = screen.getByText("hz modules.system.daemon");
    expect(name.closest("[data-fitted-name]")).toHaveAttribute("title", "hz modules.system.daemon");
    await expectAccessible(container);
  });

  it("with wrap, keeps a long name whole on up to two lines instead of shortening it", async () => {
    const whole = "hz modules.system.doctor.activity.sampler.reader";
    const { container } = render(<FittedName wrap text={whole} />);
    const name = screen.getByText(whole);
    expect(name).toHaveAttribute("title", whole);
    expect(name).toHaveClass("line-clamp-2");
    expect(name.closest("[data-fitted-name]")).not.toHaveClass("truncate");
    expect(container.textContent).toBe(whole);
    await expectAccessible(container);
  });
});

describe("legendWords", () => {
  const bucket = (kind: string, name: string, plugin: string | null = null) =>
    ({ kind, name, plugin, cpu_percent: 1, share: 0.1 }) as Parameters<typeof legendWords>[0];

  it("says what a bucket is in words, as the Today card does", () => {
    expect(legendWords(bucket("job", "org:calendar-reminders"))).toEqual(["Calendar reminders", "scheduled job"]);
    expect(legendWords(bucket("internal", "hz modules.system.daemon"))).toEqual([
      "hz modules.system.daemon",
      "Heinzel core",
    ]);
    expect(legendWords(bucket("connector", "github", "heinzel-github"))).toEqual(["github", "heinzel-github"]);
    expect(legendWords(bucket("operation", "system.state:publish"))).toEqual(["system.state:publish", "on request"]);
    expect(legendWords(bucket("library", "library httpx"))).toEqual(["httpx", "library"]);
    expect(legendWords(bucket("native", "native/unattributed"))).toEqual(["Native code", "not attributed"]);
    expect(legendWords(bucket("other", "other"))).toEqual(["other", null]);
  });

  it("reads a job id as words", () => {
    expect(readable("weather:watch")).toBe("Weather watch");
    expect(readable("calendar:sync")).toBe("Calendar sync");
    expect(readable("org:calendar_reminders")).toBe("Calendar reminders");
  });
});

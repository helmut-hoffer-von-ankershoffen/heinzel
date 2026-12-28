// The mood where a Heinzel is shown: the face, the word beside it, and one line of why (ADR 0221). Everything is made up.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { MOODS } from "@/components/heinzel";
import { ActivityFace } from "./ActivityFace";
import { sessionWord } from "./activity";
import { MoodLine } from "./MoodLine";
import { type HeinzelMood, knownMood, moodHere, moodLine, moodWord, tellsMood } from "./mood";

const at = new Date().toISOString();
const mood = (more: Partial<HeinzelMood> = {}): HeinzelMood => ({
  mood: "happy",
  by_facts: "happy",
  facts: [],
  said: "",
  why: "",
  ...more,
});
const KINDS = ["done", "partly", "failed", "late", "taken", "turned-down", "waits", "thanked"] as const;

describe("a mood", () => {
  it("has a word of its own for each face", () => {
    expect(new Set(MOODS.map(moodWord)).size).toBe(MOODS.length);
  });

  it("takes the place of Idle, and never of what a Heinzel does or waits for", () => {
    const one = { state: "asleep", mood: mood({ mood: "down" }) };
    expect(sessionWord({ ...one, activity: "idle" })).toBe("A bit down");
    expect(sessionWord({ ...one, activity: "waiting_for_you" })).toBe("Waiting for you");
    expect(sessionWord({ ...one, activity: "idle", state: "retired" })).toBe("Retired");
    // One that something happened to is new no more; one that nothing happened to still is.
    expect(sessionWord({ ...one, activity: "idle", state: "proposed" })).toBe("A bit down");
    expect(sessionWord({ activity: "idle", state: "proposed", mood: mood({ mood: "calm" }) })).toBe("New");
    expect(sessionWord({ state: "asleep", activity: "idle" })).toBe("Idle"); // an older hz sends none
    expect(sessionWord({ state: "asleep", activity: "idle", mood: mood({ mood: "new" as never }) })).toBe("Idle");
  });

  it("sleeps in the list and is awake in the chat you have open", () => {
    const asleep = { state: "asleep", activity: "idle" as const, mood: mood({ mood: "asleep" }) };
    expect(sessionWord(asleep)).toBe("Asleep");
    expect(sessionWord(asleep, true)).toBe("Calm");
    expect(moodHere(asleep.mood)).toBe("calm");
    const { container, rerender } = render(
      <ActivityFace appearance={undefined} activity="idle" mood={asleep.mood} className="size-6" />,
    );
    const shown = () => container.querySelector("svg")?.dataset.mood;
    expect(shown()).toBe("asleep");
    rerender(<ActivityFace appearance={undefined} activity="idle" mood={asleep.mood} awake className="size-6" />);
    expect(shown()).toBe("calm");
  });

  it("is said beside the face where the face says something, and is unknown when hz says none", () => {
    expect(MOODS.filter(tellsMood)).toEqual(["overjoyed", "happy", "bored", "restless", "down", "needs-help"]);
    expect(knownMood(null)).toBeUndefined();
    expect(tellsMood(undefined)).toBe(false);
  });
});

describe("the line that says why", () => {
  it("is its own sentence if it said one, else what led there, the newest first", () => {
    const facts = [
      { kind: "failed" as const, at, title: "Mail", times: 1 },
      { kind: "done" as const, at, title: "Water", times: 3 },
      { kind: "thanked" as const, at, title: "", times: 1 },
    ];
    expect(moodLine(mood({ facts, said: "I try again at seven." }))).toBe("“I try again at seven.”");
    expect(moodLine(mood({ facts }))).toMatch(
      /^“Mail” failed today at \d\d:\d\d · “Water” done 3 times, last today at \d\d:\d\d$/,
    );
    expect(moodLine(mood())).toBe("");
    expect(moodLine(undefined)).toBe("");
  });

  it("has words for everything that can happen, once and several times, and none of them blames you", () => {
    for (const kind of KINDS)
      for (const times of [1, 2]) {
        const line = moodLine(mood({ facts: [{ kind, at, title: "", times }] }));
        expect(line).not.toContain("mood.");
        expect(line.replace(/thank you/i, "")).not.toMatch(/\byou\b|\byour\b|ignored|forgot/i);
        if (times > 1) expect(line).toContain("2");
      }
  });

  it("has words for company, for a quiet day and for the surroundings, which count once", () => {
    const line = (kind: NonNullable<HeinzelMood["facts"]>[number]["kind"], title = "") =>
      moodLine(mood({ facts: [{ kind, at, title, times: 1 }] }));
    expect(line("talked")).toMatch(/^A talk with you today at \d\d:\d\d$/);
    expect(line("exchanged", "Nele")).toMatch(/^Messages with Nele today at/);
    expect(line("exchanged")).toMatch(/^Messages with another Heinzel today at/);
    expect(line("quiet")).toMatch(/^Nothing has happened since today at/);
    for (const kind of ["no-net", "mac-busy", "sun", "snow"] as const) expect(line(kind)).not.toMatch(/mood\.|\{/);
  });

  it("shows its words as words, never as markup", () => {
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { enabled: false } } })}>
        <MoodLine mood={mood({ said: "<b>Fine</b> and [well](x)" })} />
      </QueryClientProvider>,
    );
    expect(screen.getByText("“<b>Fine</b> and [well](x)”")).toBeInTheDocument();
  });
});

import { beforeEach, expect, it } from "vitest";
import { job, morning, talks } from "@/test/jobs";
import {
  type Draft,
  draftOf,
  EXAMPLES,
  emptyDraft,
  emptyFolder,
  exampleOf,
  examplesFor,
  jobOf,
  keepDraft,
  keptDraft,
  problemsOf,
} from "./draft";

beforeEach(() => sessionStorage.clear());

const draft = (more: Partial<Draft>): Draft => ({ ...emptyDraft(), ...more });

it("fills the form with a job and makes the very same job again", () => {
  const full = job({ may: [...job().may, { kind: "read", data: "mail" }], tell: "never", minutes: 9 });
  expect(jobOf(draftOf(full))).toEqual(full);
  const often = job({ when: { times: [], days: [], every_minutes: 45 }, may: [] });
  expect(jobOf(draftOf(often))).toEqual(often);
  const asked = job({ when: { times: [], days: [], every_minutes: null }, may: [] });
  expect(jobOf(draftOf(asked))).toEqual(asked);
});

it.each([
  ["a private life", morning()],
  ["a team at work", talks()],
  ["a watch over a project", job()],
])("fills the form with %s and back", (_, one) => {
  expect(jobOf(draftOf(one))).toEqual(one);
});

it("starts from everyday life, then work, then a watch, each ready to be asked for", () => {
  const [day, atWork, watch] = EXAMPLES.map((example) => exampleOf(example, emptyDraft()));
  for (const one of [day, atWork, watch])
    for (const step of [0, 1, 2]) expect(problemsOf(one as Draft, step)).toEqual({});
  expect(jobOf(day as Draft)).toMatchObject({
    title: "Prepare my day",
    when: { times: ["07:00"], days: ["mon", "tue", "wed", "thu", "fri"] },
    may: [{ kind: "read", data: "calendar" }],
  });
  expect(jobOf(atWork as Draft).when).toEqual({ times: ["08:00"], days: ["mon"], every_minutes: null });
  expect(jobOf(watch as Draft).may).toMatchObject([{ kind: "commands", folder: "~/blog" }]);
});

it("offers no example that reads what no job can read here", () => {
  expect(examplesFor(["work-items", "calendar"])).toEqual(["day", "talks", "blog"]);
  expect(examplesFor(["calendar"])).toEqual(["day", "blog"]);
  expect(examplesFor([])).toEqual(["blog"]);
});

it("says what each step still needs", () => {
  expect(problemsOf(emptyDraft(), 0)).toEqual({ title: "Give it a short name.", task: "Say what it should do." });
  expect(problemsOf(draft({ times: [] }), 1)).toEqual({ times: "Choose a time." });
  expect(problemsOf(draft({ times: ["08:00", ""] }), 1)).toEqual({ times: "Choose a time." });
  expect(problemsOf(draft({ times: ["08:00", "08:00"] }), 1)).toEqual({ times: "The same time stands here twice." });
  for (const every of ["4", "1441", "7.5", ""])
    expect(problemsOf(draft({ how: "every", every }), 1)).toHaveProperty("every");
  expect(problemsOf(draft({ how: "every", every: "5" }), 1)).toEqual({});
  expect(problemsOf(draft({ how: "asked", times: [] }), 1)).toEqual({});
  expect(problemsOf(emptyDraft(), 2)).toEqual({});
});

it.each([
  ["blog", "Write the whole path, starting with ~/ or /."],
  ["~/", "Choose one folder, not all of them."],
  ["/", "Choose one folder, not all of them."],
  ["~/blog", undefined],
  ["/srv/blog", undefined],
])("reads the folder %s", (folder, problem) => {
  const one = { ...emptyFolder(), folder };
  expect(problemsOf(draft({ folders: [one] }), 2)[`${one.key}:folder`]).toBe(problem);
});

it.each([
  [{ line: "" }, "line", "Write the command."],
  [{ line: "ls | wc" }, "line", "One program and its words, no shell. A word that holds such a sign goes in quotes."],
  [
    { line: "bin/check-links --json" },
    "line",
    "Start with the program's name alone, like sh or python3, not with bin/check-links",
  ],
  [
    { line: "git log --since={yesterday}" },
    "line",
    "The date must stand alone, with spaces around it: --since={yesterday}",
  ],
  [{ says: "" }, "says", "Say what its answer tells."],
  [{ codes: "0, x" }, "codes", "Write one to eight numbers from 0 to 255."],
  [{ codes: "256" }, "codes", "Write one to eight numbers from 0 to 255."],
  [{ codes: "" }, "codes", "Write one to eight numbers from 0 to 255."],
  [{ keep: "stale, due..items" }, "keep", "Write names with commas, and a dot for one inside another."],
])("refuses %j", (more, field, problem) => {
  const folder = emptyFolder();
  const command = { ...folder.commands[0], says: "What changed", line: "git status", ...more } as never;
  const found = problemsOf(draft({ folders: [{ ...folder, folder: "~/blog", commands: [command] }] }), 2);
  expect(found).toEqual({ [`${folder.commands[0]?.key}:${field}`]: problem });
});

it("keeps a draft for this tab, for its own job only, and forgets what it cannot read", () => {
  const kept = { draft: draft({ title: "Half" }), step: 1 };
  keepDraft("one", null, kept);
  expect(keptDraft("one", null)).toEqual(kept);
  expect(keptDraft("one", "job")).toBeNull();
  expect(keptDraft("two", null)).toBeNull();
  keepDraft("one", null, null);
  expect(keptDraft("one", null)).toBeNull();
  sessionStorage.setItem("hz.job-draft.one.new", '{"draft":{"title":"older"},"step":2}');
  expect(keptDraft("one", null)).toBeNull();
});

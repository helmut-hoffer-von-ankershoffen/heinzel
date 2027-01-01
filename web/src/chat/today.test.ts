import { describe, expect, it } from "vitest";
import type { SchemaHealthReport, SchemaJobInfo, SchemaNoticeList, SchemaProfile } from "@/api/client";
import { reportComparison } from "@/heinzel/jobs/ReportComparison";
import { doctorCards, eventCards, jobCards, outdated, profileCards } from "./today";

const report = (status: string, checks: Record<string, { name: string; status: string }[]>) =>
  ({ status, checks }) as unknown as SchemaHealthReport;

describe("The Today cards from the doctor's report", () => {
  it("keeps a notice when a named check did not answer, until a check actually reports up", () => {
    const notice = { kind: "doctor" as const, key: "doctor:degraded:org: profile|system.daemon: disk" };
    const checks = { org: [{ name: "profile", status: "degraded" }] };
    expect(outdated(notice, report("degraded", checks))).toBe(false);
    expect(outdated(notice, report("up", {}))).toBe(false);
    expect(outdated(notice, report("up", { org: [{ name: "profile", status: "up" }] }))).toBe(false);
    expect(outdated(notice, report("degraded", { ...checks, "system.daemon": [{ name: "disk", status: "up" }] }))).toBe(
      true,
    );
  });

  it("has none while everything is up or nothing is read yet", () => {
    expect(doctorCards(undefined)).toEqual([]);
    expect(doctorCards(report("up", {}))).toEqual([]);
  });

  it("says the doctor's own sentence and calls a down report bad, a degraded one a warning", () => {
    const checks = {
      web: [
        { name: "port", status: "down" },
        { name: "ok", status: "up" },
      ],
    };
    const headline = {
      title: "The web service isn't ready",
      detail: "Doctor shows how to fix it.",
      calm: false,
      fresh: false,
    };
    const [down] = doctorCards({ ...report("down", checks), headline });
    const [degraded] = doctorCards({ ...report("degraded", checks), headline });
    expect(down).toMatchObject({ tone: "bad", title: headline.title, detail: headline.detail, route: "/doctor" });
    expect(degraded?.tone).toBe("warn");
  });

  it("is one card for four checks, whose id names them all", () => {
    const checks = { m: ["a", "b", "c", "d"].map((name) => ({ name, status: "down" })) };
    // The top finding has lasted a minute, but the other three only just appeared.
    const headline = {
      title: "Your AI isn't signed in",
      detail: "Sign in under Settings, AI.",
      next_step: "Sign in under Settings, AI.",
      calm: false,
      fresh: false,
    };
    const cards = doctorCards({ ...report("down", checks), headline });
    expect(cards).toHaveLength(1);
    expect(cards[0]).toMatchObject({
      title: headline.title,
      detail: "Sign in under Settings, AI. 3 more checks.",
      id: "doctor:down:m a,m b,m c,m d",
    });
  });

  it("uses the singular for one other check and leaves the count out when there are none", () => {
    const headline = {
      title: "Notifications are out of date",
      detail: "Heinzel replaces them with the next notification. 1 more in Doctor.",
      next_step: "Heinzel replaces them with the next notification.",
      calm: true,
      fresh: false,
    };
    const check = { name: "notifier", status: "degraded" };
    const other = { name: "other", status: "degraded" };
    const detail = (checks: (typeof check)[]) =>
      doctorCards({ ...report("degraded", { m: checks }), headline })[0]?.detail;
    expect(detail([check, other])).toBe("Heinzel replaces them with the next notification. 1 more check.");
    expect(detail([check, { ...other, status: "up" }])).toBe("Heinzel replaces them with the next notification.");
  });

  it("keeps its id when only the words change, so a dismissed card stays away after an update", () => {
    const checks = { m: [{ name: "a", status: "down" }] };
    const said = (title: string) =>
      doctorCards({ ...report("down", checks), headline: { title, detail: "", calm: false, fresh: false } })[0];
    expect(said("one")?.id).toBe(said("two")?.id);
  });

  it("only says what Heinzel mends by itself, and comes back as a warning when that fails", () => {
    const checks = { m: [{ name: "a", status: "degraded" }] };
    const headline = { title: "A stopped", detail: "Heinzel tries again by itself." };
    const [calm] = doctorCards({ ...report("degraded", checks), headline: { ...headline, calm: true, fresh: false } });
    const [failed] = doctorCards({
      ...report("degraded", checks),
      headline: { ...headline, calm: false, fresh: false },
    });
    expect([calm?.tone, failed?.tone]).toEqual(["info", "warn"]);
    expect(calm?.id).not.toBe(failed?.id); // dismissing the calm card says nothing about the warning
    expect(
      doctorCards({ ...report("down", checks), headline: { ...headline, calm: true, fresh: false } })[0]?.tone,
    ).toBe("bad");
  });

  it("waits with what was found less than a minute ago: a restart after an update passes by itself", () => {
    const checks = { "system.daemon": [{ name: "checks", status: "degraded" }] };
    const headline = { title: "Heinzel is being updated", detail: "It starts again by itself.", calm: true };
    expect(doctorCards({ ...report("degraded", checks), headline: { ...headline, fresh: true } })).toEqual([]);
    expect(doctorCards({ ...report("degraded", checks), headline: { ...headline, fresh: false } })).toHaveLength(1);
  });

  it("names the connector whose sign-in mends it, so the card has the button", () => {
    const checks = { fictional: [{ name: "tool", status: "degraded" }] };
    const headline = { title: "Example asks you to sign in", detail: "Right here.", calm: false, fresh: false };
    const [card] = doctorCards({ ...report("degraded", checks), headline: { ...headline, sign_in: "fictional" } });
    expect(card?.signIn).toBe("fictional");
    expect(doctorCards({ ...report("degraded", checks), headline })[0]).not.toHaveProperty("signIn");
  });

  it("counts the checks when the server does not word them yet", () => {
    const one = { m: [{ name: "a", status: "down" }] };
    const two = { m: [...one.m, { name: "b", status: "degraded" }] };
    expect(doctorCards(report("down", one))[0]).toMatchObject({ title: "Doctor: 1 check needs attention", detail: "" });
    expect(doctorCards(report("down", two))[0]?.title).toBe("Doctor: 2 checks need attention");
  });

  it("changes the id when what fails changes, so a dismissed card comes back", () => {
    const one = doctorCards(report("down", { m: [{ name: "a", status: "down" }] }))[0]?.id;
    const two = doctorCards(report("down", { m: [{ name: "b", status: "down" }] }))[0]?.id;
    expect(one).not.toBe(two);
  });
});

describe("The Today cards from the daemon's jobs", () => {
  it("shows only jobs that failed or have a problem", () => {
    const jobs = [
      { job: "fine", last_disposition: "ok" },
      { job: "broke", last_disposition: "failed", last_as_of: "2026-11-10T10:00:00Z" },
      { job: "stuck", last_disposition: "ok", problem: "no schedule" },
    ] as unknown as SchemaJobInfo[];
    const cards = jobCards(jobs);
    expect(cards.map((card) => card.id.split(":")[1])).toEqual(["broke", "stuck"]);
    expect(cards[1]?.detail).toBe("no schedule");
    expect(cards[0]?.detail).toMatch(/^Last run /);
    expect(cards[0]).toMatchObject({ tone: "bad", route: "/contracts" });
  });

  it("shows a quarantined job with since when and why, though its last run worked", () => {
    const quarantine = { since: "2026-12-17T10:00:00Z", reason: "killed: ran longer than 0:15:00", lifted_by: "x" };
    const jobs = [{ job: "weather:watch", last_disposition: "rendered", quarantine }] as unknown as SchemaJobInfo[];
    const [card] = jobCards(jobs);
    expect(card).toMatchObject({ tone: "bad", title: "Quarantined: weather:watch" });
    expect(card?.detail).toMatch(/^Not run since .+: killed: ran longer than 0:15:00$/);
    const unknown = [{ job: "a", quarantine: { ...quarantine, since: null } }] as unknown as SchemaJobInfo[];
    expect(jobCards(unknown)[0]?.detail).toBe("killed: ran longer than 0:15:00");
  });

  it("has none without jobs", () => {
    expect(jobCards(undefined)).toEqual([]);
  });
});

describe("The Today card from your profile", () => {
  it("asks to finish an incomplete profile and says what is missing", () => {
    const card = profileCards({ complete: false, missing: ["name", "city"] } as unknown as SchemaProfile)[0];
    expect(card).toMatchObject({ tone: "info", route: "/profile", id: "profile:name,city" });
    expect(card?.detail).toContain("name, city");
  });

  it("has none for a complete or unread profile", () => {
    expect(profileCards({ complete: true, missing: [] } as unknown as SchemaProfile)).toEqual([]);
    expect(profileCards(undefined)).toEqual([]);
  });
});

describe("The Today cards from notices", () => {
  const now = Date.parse("2026-11-11T12:00:00Z");
  const notice = (id: string, at: string, kind = "info", key = `${kind}:${id}`) => ({
    id,
    at,
    kind,
    key,
    title: id,
    body: "b",
    route: "/x",
  });
  const list = (...notices: ReturnType<typeof notice>[]) => ({ notices }) as unknown as SchemaNoticeList;

  it("keeps only the notices of the last day", () => {
    const cards = eventCards(list(notice("new", "2026-11-11T11:00:00Z"), notice("old", "2026-11-10T11:00:00Z")), now);
    expect(cards.map((card) => card.id)).toEqual(["event:new"]);
  });

  it("shows at most five, each with its detail and route", () => {
    const many = Array.from({ length: 8 }, (_, i) => notice(`n${i}`, "2026-11-11T11:00:00Z"));
    const cards = eventCards(list(...many), now);
    expect(cards).toHaveLength(5);
    expect(cards[0]).toMatchObject({ detail: "b", route: "/x" });
  });

  it("calls failures bad, doctor notices a warning and the rest info", () => {
    const tones = eventCards(
      list(
        notice("a", "2026-11-11T11:00:00Z", "failed"),
        notice("b", "2026-11-11T11:00:00Z", "doctor"),
        notice("c", "2026-11-11T11:00:00Z", "draft"),
      ),
      now,
    ).map((card) => card.tone);
    expect(tones).toEqual(["bad", "warn", "info"]);
  });

  it("calls a doctor notice of a down check bad, from its key", () => {
    const [card] = eventCards(
      list(notice("d", "2026-11-11T11:00:00Z", "doctor", "doctor:down:system.disk: storage")),
      now,
    );
    expect(card?.tone).toBe("bad");
  });

  it("has none when the notify module is off", () => {
    expect(eventCards(undefined, now)).toEqual([]);
  });
});

describe("the two measurements on a job report", () => {
  it.each([
    "Your Mac’s processor is at 92 °C, above the 74 °C limit, at 12:05 on Monday, 5 April 2027, just as it became busy. The fan is running at 64%, and macOS is not slowing it down for heat.",
    "At 10:39 on Mon 5 Apr 2027 the Mac’s processor reads 92 °C, above your 74 °C limit. It is still busy; the fan runs at 65%.",
  ])("retains the complete CPU notice and compares only its temperature", (text) => {
    expect(reportComparison(text)).toMatchObject({ label: "CPU", reading: 92, limit: 74, scale: 92, body: text });
  });

  it.each([
    ["Speicher 82,5 % · Grenzwert 80 %", ""],
    ["Speicher 82,5 % · Grenzwert 80 %. ", ""],
    ["Speicher 82,5 % · Grenzwert 80 %. Mehr dazu.", "Mehr dazu."],
    ["Speicher 82,5 % · Grenzwert 80 %\nMehr dazu.", "Mehr dazu."],
  ])("charts the two labelled values and preserves the remaining report", (text, body) => {
    expect(reportComparison(text)).toMatchObject({ label: "Speicher", reading: 82.5, limit: 80, scale: 100, body });
  });

  it.each([
    ["Pool temperature 22.5 °C · Target 24 °C.", "Pool temperature", 22.5, 24],
    ["CPU 83 °C · Limit 76 °C. No thermal throttling detected.", "CPU", 83, 76],
    ["Latency 32 ms · Limit 50 ms. The reading is 18 ms below the limit.", "Latency", 32, 50],
    ["Storage 86 % · Target 85 %. Usage is 1 percentage point above the target.", "Storage", 86, 85],
    ["Memory usage 86% · Limit 80%.", "Memory usage", 86, 80],
    ["Luftfeuchte 43 % · Ziel 50 %.", "Luftfeuchte", 43, 50],
  ])("charts the label the job chose for its current reading", (text, label, reading, limit) => {
    expect(reportComparison(text)).toMatchObject({ label, reading, limit });
  });

  it.each([
    "Latency 32 ms · Limit 50 ms.old reading",
    "No reading. The last report said 92 °C, above the 74 °C limit.",
    "CPU 92 °C · Limit 74 %",
    "CPU 92 °C · Limit 74 °C · CPU 80 °C",
    "Yesterday CPU 92 °C · Limit 74 °C",
    "CPU 0 °C · Limit 74 °C. Disregard this value. The sensor is disconnected.",
    "CPU 92 °C · Limit 74 °C. Fan at 63%. Please disregard.",
    "Temperature 16 °C · Target 22 °C. The reading is 6 °C above the target.",
    "Temperature 16 °C · Target 22 °C. The reading is 7 °C below the target.",
    "Temperature 16 °C · Target 22 °C. The reading is 6 °F below the target.",
    "CPU 90 °C · Limit 74 °C. Other unrelated prose.",
    "CPU 92 °C · Limit 74 °C. That was the last reading. The sensor is offline.",
    "CPU 0 °C · Limit 74 °C. The sensor returned an error, so there is no current reading.",
    "CPU 91 °C · Limit 74 °C. Correction: this measurement is invalid.",
    "CPU 0 °C · Grenze 74 °C. Der Sensor meldet einen Fehler.",
    "Speicher 89 % · Grenze 75 %. Der Wert ist veraltet.",
    "Latenz 33 ms · Ziel 50 ms. Keine aktuelle Messung verfügbar.",
    "CPU 150 % · Limit 80 %",
    "Your Mac’s processor is at 60 °C, above the 74 °C limit.",
    "Your Mac’s processor is at 92 °C, above the 74 °C limit. That reading is stale.",
  ])("keeps an ambiguous report as text", (text) => {
    expect(reportComparison(text)).toBeNull();
  });
});

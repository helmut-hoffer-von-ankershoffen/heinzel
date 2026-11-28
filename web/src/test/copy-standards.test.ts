// Pane microcopy standard from design/README.md (research/pane-microcopy-2026-11-08.md):
// - a sentence in a pane, card or popover is at most ~60 characters; longer content belongs in Details or a tooltip;
// - no internal state words reach the person (requested, applied, verified, owning, ...);
// - a control has at most one status line.
// ALLOW only shrinks: every entry needs a reason, and an entry whose string now passes must be deleted.
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..");
const MAX = 60;
const PLACEHOLDER = 12;
const PANE =
  /^(contrib\.toggle|daemon|lifecycle|durable|pluginsPending|updates|autoUpdate|notify|plugins\.operation|op)\./;
// "backend": the hz side is the Workspace in every user-facing string (owner, 2026-11-28).
const BANNED = /\b(requested|applied|verified|owning|apply|intent|mapping|origin|handler|readiness|backend)\b/i;

const ALLOW: Record<string, string> = {
  "durable.failed": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.preservationFailed": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.draftUnreadable": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.scheduleEmpty": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.daemonAbsent": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.daemonPaused": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.daemonCadence": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.daemonVersionNeedsCheck": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.daemonNeedsCheck": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.daemonStatusUnavailable": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.scheduleIntentPrepared": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.scheduleReviewStale": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.scheduleReviewFailed": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.scheduleApprovalInterrupted":
    "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.scheduleOutcomeUnknown": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.scheduleFailed": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.agentUnavailable": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.proposalInterrupted": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "durable.proposalOutcomeUnknown": "sweep backlog: durable and operation copy, rewrite when the pane is next touched",
  "lifecycle.action": "sweep backlog row in research/pane-microcopy-2026-11-08.md",
  "lifecycle.targetAction": "sweep backlog row in research/pane-microcopy-2026-11-08.md",
  "lifecycle.question": "sweep backlog row in research/pane-microcopy-2026-11-08.md",
  "lifecycle.phase.applied": "sweep backlog row in research/pane-microcopy-2026-11-08.md",
};

function entries(): [string, string][] {
  const text = [join(SRC, "i18n.ts"), ...readdirSync(join(SRC, "messages")).map((name) => join(SRC, "messages", name))]
    .map((file) => readFileSync(file, "utf8"))
    .join("\n");
  return [...text.matchAll(/^\s*"([^"]+)":\s*"((?:[^"\\]|\\.)*)",?\s*$/gm)].map((m) => [m[1] ?? "", m[2] ?? ""]);
}

const length = (value: string) => value.replace(/\{[^}]*\}/g, "x".repeat(PLACEHOLDER)).length;

function violations(): string[] {
  return entries()
    .filter(([key, value]) => (PANE.test(key) && length(value) > MAX) || BANNED.test(value))
    .map(([key]) => key);
}

describe("pane copy", () => {
  it("keeps pane strings short and free of internal state words, apart from the shrinking allowlist", () => {
    expect(violations().filter((key) => !(key in ALLOW))).toEqual([]);
  });

  it("drops an allowlist entry as soon as its string passes", () => {
    const found = new Set(violations());
    expect(Object.keys(ALLOW).filter((key) => !found.has(key))).toEqual([]);
  });

  it("gives every allowlist entry a reason", () => {
    expect(Object.entries(ALLOW).filter(([, reason]) => reason.trim().length < 10)).toEqual([]);
  });

  it("renders at most one status line per toggle", () => {
    const text = readFileSync(join(SRC, "components", "ContributionToggle.tsx"), "utf8");
    expect(text.match(/role="status"/g)?.length ?? 0).toBeLessThanOrEqual(1);
  });
});

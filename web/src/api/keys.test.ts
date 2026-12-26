// Every key keeps the array it had before it moved into `keys`, so the query cache cannot tell the difference.
import { describe, expect, it } from "vitest";
import { chatKey } from "./chat";
import { daemonStatusKey } from "./daemon";
import { keys } from "./keys";
import { pluginChangeKey } from "./queries";

type Leaf = readonly unknown[] | ((...args: never[]) => readonly unknown[]);
type Branch = { readonly [name: string]: Leaf | Branch };

// A sample argument by parameter type where "x" would not fit it.
const SAMPLE: Record<string, unknown> = { "system.changelog": false };

function leaves(branch: Branch, path: string[] = []): [string, readonly unknown[]][] {
  return Object.entries(branch).flatMap(([name, value]) => {
    const at = [...path, name];
    if (Array.isArray(value)) return [[at.join("."), value]] as [string, readonly unknown[]][];
    if (typeof value === "function") {
      const id = at.join(".");
      return [[id, (value as (arg: unknown) => readonly unknown[])(id in SAMPLE ? SAMPLE[id] : "x")]] as [
        string,
        readonly unknown[],
      ][];
    }
    return leaves(value as Branch, at);
  });
}

function branches(branch: Branch, path: string[] = []): [string[], Branch][] {
  return [
    [path, branch],
    ...Object.entries(branch).flatMap(([name, value]) =>
      Array.isArray(value) || typeof value === "function" ? [] : branches(value as Branch, [...path, name]),
    ),
  ];
}

describe("query keys", () => {
  it.each([
    ["doctor", keys.system.doctor, ["system", "doctor"]],
    ["doctor activity", keys.system.doctorActivity(300), ["system", "doctor", "activity", 300]],
    ["config show", keys.system.config.show, ["system", "config", "show"]],
    ["org show", keys.org.show, ["org", "show"]],
    ["team show", keys.team.show, ["team", "show"]],
    ["heinzel list", keys.heinzel.list, ["heinzel", "list"]],
    ["heinzel show", keys.heinzel.show("x"), ["heinzel", "show", "x"]],
    ["daemon status", keys.system.daemon.status, ["system", "daemon", "status"]],
    ["daemon jobs", keys.system.daemon.jobs, ["system", "daemon", "jobs"]],
    ["expert", keys.system.expert, ["system", "expert"]],
    ["runner chat show", keys.system.runner.chat.show("x"), ["system", "runner", "chat", "show", "x"]],
    ["plugin operation", keys.system.plugin.operation("x"), ["system", "plugin", "operation", "x"]],
    ["plugin change", keys.system.plugin.change, ["system", "plugin", "change"]],
    ["plugin all", keys.system.plugin.all, ["system", "plugin"]],
    ["plugin search", keys.system.plugin.search.text("x"), ["system", "plugin", "search", "x"]],
    ["ui all", keys.ui.all, ["ui"]],
    ["ui status", keys.ui.status, ["ui", "status"]],
    ["changelog", keys.system.changelog(false), ["system", "changelog", false]],
    ["news", keys.system.news(true), ["system", "changelog", "news", true]],
    ["notify list", keys.system.notify.list, ["system", "notify", "list"]],
    [
      "runner chat durable",
      keys.system.runner.chat.durable("c", 2, "s"),
      ["system", "runner", "chat", "show", "c", "durable", 2, "s"],
    ],
    ["sessions", keys.heinzel.sessions, ["heinzel", "sessions"]],
    ["session", keys.heinzel.session("s"), ["heinzel", "session", "s"]],
    ["session page", keys.heinzel.session("s", "p"), ["heinzel", "session", "s", "p"]],
    [
      "agent contract review",
      keys.heinzel.agentContractReview("s", "r"),
      ["heinzel", "agent-contract-review", "s", "r"],
    ],
    ["agent proposal", keys.heinzel.agentProposal("s"), ["heinzel", "agent-proposal", "s"]],
    ["agent schedule", keys.heinzel.agentSchedule("s", "r"), ["heinzel", "agent-schedule", "s", "r"]],
    [
      "agent schedule contract reviews",
      keys.heinzel.agentScheduleContractReview.all("s"),
      ["heinzel", "agent-schedule-contract-review", "s"],
    ],
    [
      "agent schedule contract review",
      keys.heinzel.agentScheduleContractReview.show("s", undefined),
      ["heinzel", "agent-schedule-contract-review", "s", undefined],
    ],
    ["agent schedules", keys.heinzel.agentSchedules.all("s"), ["heinzel", "agent-schedules", "s"]],
    ["agent schedules page", keys.heinzel.agentSchedules.page("s", 0), ["heinzel", "agent-schedules", "s", 0]],
    ["captured write activity", keys.heinzel.capturedWriteActivity.all, ["heinzel", "captured-write-activity"]],
    [
      "captured write activity view",
      keys.heinzel.capturedWriteActivity.show("v", "s", null),
      ["heinzel", "captured-write-activity", "v", "s", null],
    ],
    ["chat turn state", keys.heinzel.chatTurnState("s", "r"), ["heinzel", "chat-turn-state", "s", "r"]],
    ["connected read options", keys.heinzel.connectedReadOptions("s"), ["heinzel", "connected-read-options", "s"]],
    [
      "connected read review",
      keys.heinzel.connectedReadReview("s", null),
      ["heinzel", "connected-read-review", "s", null],
    ],
    ["connected read set", keys.heinzel.connectedReadSet.all("s"), ["heinzel", "connected-read-set", "s"]],
    [
      "connected read set owner",
      keys.heinzel.connectedReadSet.owner("s", "o"),
      ["heinzel", "connected-read-set", "s", "o"],
    ],
    [
      "connected read set proposal",
      keys.heinzel.connectedReadSet.proposal("s", "o"),
      ["heinzel", "connected-read-set", "s", "o", "proposal"],
    ],
    [
      "connected read set suggestion",
      keys.heinzel.connectedReadSet.suggestion("s", "o"),
      ["heinzel", "connected-read-set", "s", "o", "suggestion"],
    ],
    [
      "connected read set options",
      keys.heinzel.connectedReadSet.options("s", "o"),
      ["heinzel", "connected-read-set", "s", "o", "options"],
    ],
    [
      "connected read set approval",
      keys.heinzel.connectedReadSet.approval("s", "o"),
      ["heinzel", "connected-read-set", "s", "o", "approval"],
    ],
    [
      "connected read set review",
      keys.heinzel.connectedReadSet.review("s", "o", null),
      ["heinzel", "connected-read-set", "s", "o", "review", null],
    ],
    [
      "connected read set chat",
      keys.heinzel.connectedReadSet.chat("s", "o", "c"),
      ["heinzel", "connected-read-set", "s", "o", "chat", "c"],
    ],
    [
      "connected read set context",
      keys.heinzel.connectedReadSetContext("s"),
      ["heinzel", "connected-read-set-context", "s"],
    ],
    ["connected read state", keys.heinzel.connectedReadState("s"), ["heinzel", "connected-read-state", "s"]],
    ["input snapshot history", keys.heinzel.inputSnapshotHistory("s"), ["heinzel", "input-snapshot-history", "s"]],
    [
      "latest schedule suggestion",
      keys.heinzel.latestScheduleSuggestion("s"),
      ["heinzel", "latest-schedule-suggestion", "s"],
    ],
    [
      "latest source suggestion",
      keys.heinzel.latestSourceSuggestion("s"),
      ["heinzel", "latest-source-suggestion", "s"],
    ],
    [
      "notification proposal",
      keys.heinzel.notificationProposal("s", "r"),
      ["heinzel", "notification-proposal", "s", "r"],
    ],
    ["notification proposals", keys.heinzel.notificationProposals.all("s"), ["heinzel", "notification-proposals", "s"]],
    [
      "notification proposals page",
      keys.heinzel.notificationProposals.page("s", 0),
      ["heinzel", "notification-proposals", "s", 0],
    ],
    ["profile proposal", keys.heinzel.profileProposal("s"), ["heinzel", "profile-proposal", "s"]],
    ["release draft activity", keys.heinzel.releaseDraftActivity.all, ["heinzel", "release-draft-activity"]],
    [
      "release draft activity view",
      keys.heinzel.releaseDraftActivity.show(3, "s"),
      ["heinzel", "release-draft-activity", 3, "s"],
    ],
    [
      "scheduled notification attempts",
      keys.heinzel.scheduledNotificationAttempts.all("s"),
      ["heinzel", "scheduled-notification-attempts", "s"],
    ],
    [
      "scheduled notification attempts page",
      keys.heinzel.scheduledNotificationAttempts.page("s", 0),
      ["heinzel", "scheduled-notification-attempts", "s", 0],
    ],
    [
      "scheduled notification attempts to review",
      keys.heinzel.scheduledNotificationAttempts.needsReview("s"),
      ["heinzel", "scheduled-notification-attempts", "s", "needs-review"],
    ],
    ["tool activity", keys.heinzel.toolActivity.all("s"), ["heinzel", "tool-activity", "s"]],
    ["tool activity limit", keys.heinzel.toolActivity.limit("s", 20), ["heinzel", "tool-activity", "s", 20]],
  ])("keeps the %s key as it was", (_name, key, before) => {
    expect(key).toEqual(before);
  });

  it("gives every key one home: no two entries produce the same array", () => {
    const seen = new Map<string, string>();
    const twice: string[] = [];
    for (const [id, value] of leaves(keys)) {
      const text = JSON.stringify(value);
      const other = seen.get(text);
      if (other) twice.push(`${other} = ${id}`);
      seen.set(text, id);
    }
    expect(twice).toEqual([]);
  });

  it("starts every key with its top-level branch's name", () => {
    expect(leaves(keys).filter(([id, value]) => value[0] !== id.split(".")[0])).toEqual([]);
  });

  it("makes every `all` entry a strict prefix of each key beside and below it", () => {
    const wrong: string[] = [];
    for (const [path, branch] of branches(keys)) {
      // A function `all` (one session's keys) is sampled with the same "x" its siblings get.
      const all =
        typeof branch.all === "function" ? (branch.all as (arg: unknown) => readonly unknown[])("x") : branch.all;
      if (!Array.isArray(all)) continue;
      for (const [id, value] of leaves(branch, path)) {
        if (id === [...path, "all"].join(".")) continue;
        const prefix = value.length > all.length && all.every((part, index) => value[index] === part);
        if (!prefix) wrong.push(id);
      }
    }
    expect(wrong).toEqual([]);
  });

  it("keeps the old exported names as the same entries for importers outside api/", () => {
    expect(daemonStatusKey).toBe(keys.system.daemon.status);
    expect(pluginChangeKey).toBe(keys.system.plugin.change);
    expect(chatKey("x")).toEqual(keys.system.runner.chat.show("x"));
  });
});

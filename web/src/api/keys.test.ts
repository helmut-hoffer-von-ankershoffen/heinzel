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
      const all = branch.all;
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

import { expect, it } from "vitest";
import { suggestTeamShortName } from "./shortName";
// The same vectors drive Python's `suggest_team_short_name` (team_module_test.py), so CLI, MCP and web agree.
import vectors from "./shortName.vectors.json";

it.each(vectors.suggestions)("suggests a short name for %j", (name, expected) => {
  expect(suggestTeamShortName(name as string)).toBe(expected);
});

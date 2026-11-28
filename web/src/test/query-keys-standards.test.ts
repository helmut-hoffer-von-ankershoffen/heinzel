// Query and mutation keys have one home, `api/keys.ts` (see the web construction ADR): outside it a key is read from
// `keys`, never written as an array, a spread, a local constant or an old alias such as `daemonStatusKey`.
// NOT_CONVERTED only shrinks: every entry needs a reason, and an entry whose file now passes must be deleted.
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";

const SRC = join(__dirname, "..");
const KEY_PROPERTIES = new Set(["queryKey", "mutationKey"]);
const KEY_FIRST_ARGUMENT = new Set([
  "getQueryData",
  "setQueryData",
  "getQueryState",
  "setQueriesData",
  "getQueriesData",
]);

const NOT_CONVERTED: Record<string, string> = {
  "about/AboutDialog.tsx": "slice 3: about",
  "about/RecentClients.tsx": "slice 3: about",
  "bookmarks/queries.ts": "slice 3: bookmarks",
  "chat/AgentContractAcceptance.tsx": "slice 2: chat",
  "chat/AgentProposalSummary.tsx": "slice 2: chat",
  "chat/AgentScheduleReview.tsx": "slice 2: chat",
  "chat/AgentSchedules.tsx": "slice 2: chat",
  "chat/ConnectedReadReview.tsx": "slice 2: chat",
  "chat/ConnectedReadSetReview.tsx": "slice 2: chat",
  "chat/DurableSession.tsx": "slice 2: chat",
  "chat/HeinzelActions.tsx": "slice 2: chat",
  "chat/MeetHeinzel.tsx": "slice 2: chat",
  "chat/NotificationPanel.tsx": "slice 2: chat",
  "chat/ReleaseDraftActivity.tsx": "slice 2: chat",
  "chat/ScheduledNotificationAttempts.tsx": "slice 2: chat",
  "chat/UncertainTurnRecovery.tsx": "slice 2: chat",
  "chat/today.ts": "slice 2: chat",
  "components/Contributions.tsx": "slice 3: components",
  "components/HiddenWidgets.tsx": "slice 3: components",
  "components/OperationDialog.tsx": "slice 3: components",
  "features/runtime/LifecycleSection.tsx": "slice 3: features",
  "features/runtime/UpdateStatus.tsx": "slice 3: features",
  "features/runtime/updates/AutoUpdate.tsx": "slice 3: features",
  "features/runtime/updates/PluginUnpin.tsx": "slice 3: features",
  "features/runtime/updates/autoUpdateApi.ts": "slice 3: features",
  "heinzel/HeinzelPage.tsx": "slice 3: heinzel",
  "heinzel/PersonalHeinzels.tsx": "slice 3: heinzel",
  "heinzel/page/LookSection.tsx": "slice 3: heinzel",
  "heinzel/page/MissionSection.tsx": "slice 3: heinzel",
  "heinzel/useNoticeLook.ts": "slice 3: heinzel",
  "layout/AiAccessSetting.tsx": "slice 3: layout",
  "layout/CalendarPanel.tsx": "slice 3: layout",
  "layout/CalendarSummary.tsx": "slice 3: layout",
  "layout/ChannelStatement.tsx": "slice 3: layout",
  "layout/ConnectorSignIn.tsx": "slice 3: layout",
  "layout/DurableHeinzelStatus.tsx": "slice 3: layout",
  "layout/FromClaudeSection.tsx": "slice 3: layout",
  "layout/PluginsPending.tsx": "slice 3: layout",
  "layout/PluginsSection.tsx": "slice 3: layout",
  "layout/StatusBar.tsx": "slice 3: layout",
  "layout/TopBar.tsx": "slice 3: layout",
  "layout/agenda.ts": "slice 3: layout",
  "notifications/ChatChannelSettings.tsx": "slice 3: notifications",
  "onboarding/OnboardingWizard.tsx": "slice 3: onboarding",
  "pages/Contracts.tsx": "slice 3: pages",
  "pages/graph/GraphView.tsx": "slice 3: pages",
  "plugins/Views.tsx": "slice 3: plugins",
  "sound/SoundEngine.tsx": "slice 3: sound",
  "sound/queries.ts": "slice 3: sound",
  "splash/Splash.tsx": "slice 3: splash",
};

const isTest = (path: string) => /\.test\.tsx?$/.test(path) || path.startsWith("test/");

function sources(dir = SRC): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return sources(path);
    return /\.tsx?$/.test(entry.name) && !entry.name.endsWith(".d.ts")
      ? [relative(SRC, path).split(sep).join("/")]
      : [];
  });
}

function leftmost(node: ts.Expression): ts.Expression {
  let at = node;
  for (;;) {
    if (ts.isPropertyAccessExpression(at) || ts.isCallExpression(at) || ts.isNonNullExpression(at)) at = at.expression;
    else if (ts.isParenthesizedExpression(at)) at = at.expression;
    // `keys["workspace-version"]`: a quoted entry name, never a computed one.
    else if (ts.isElementAccessExpression(at) && ts.isStringLiteral(at.argumentExpression)) at = at.expression;
    else return at;
  }
}

function isParameterOfEnclosingFunction(name: ts.Identifier): boolean {
  for (let at: ts.Node | undefined = name.parent; at; at = at.parent) {
    if (ts.isFunctionLike(at) && at.parameters.some((parameter) => parameter.name.getText() === name.text)) return true;
  }
  return false;
}

/** Whether `node` is a key read from `keys` (or, under `api/`, a parameter of the function it is in). */
function allowed(node: ts.Expression, inApi: boolean): boolean {
  const root = leftmost(node);
  if (!ts.isIdentifier(root)) return false;
  if (root.text === "keys" && root !== node) return true;
  return inApi && root === node && isParameterOfEnclosingFunction(root);
}

/** Every key written somewhere other than `keys`, as `path:line`. */
function violations(path: string, text: string): string[] {
  const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const inApi = path.startsWith("api/");
  const found: string[] = [];
  const report = (node: ts.Node) =>
    found.push(`${path}:${file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1}`);
  const visit = (node: ts.Node) => {
    if (ts.isPropertyAssignment(node) && KEY_PROPERTIES.has(node.name.getText(file))) {
      if (!allowed(node.initializer, inApi)) report(node.initializer);
    } else if (ts.isShorthandPropertyAssignment(node) && KEY_PROPERTIES.has(node.name.text)) {
      if (!allowed(node.name, inApi)) report(node);
    } else if (ts.isCallExpression(node) && node.arguments.length > 0) {
      const callee = node.expression;
      const name = ts.isPropertyAccessExpression(callee)
        ? callee.name.text
        : ts.isIdentifier(callee)
          ? callee.text
          : "";
      const first = node.arguments[0];
      if (KEY_FIRST_ARGUMENT.has(name) && first && !ts.isObjectLiteralExpression(first) && !allowed(first, inApi))
        report(first);
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  return found;
}

function failing(): Map<string, string[]> {
  const result = new Map<string, string[]>();
  for (const path of sources()) {
    if (isTest(path) || path === "api/keys.ts") continue;
    const found = violations(path, readFileSync(join(SRC, path), "utf8"));
    if (found.length > 0) result.set(path, found);
  }
  return result;
}

describe("query keys standard", () => {
  it.each([
    ["an array literal", "useQuery({ queryKey: ['a'] });"],
    ["a spread into an array", "useQuery({ queryKey: [...keys.ui.all, 'b'] });"],
    ["a local constant", "const KEY = ['a'] as const; useQuery({ queryKey: KEY });"],
    ["an old alias", "import { daemonStatusKey } from '@/api/daemon'; useQuery({ queryKey: daemonStatusKey });"],
    ["a literal cache write", "client.setQueryData(['a'], 1);"],
    ["a literal mutation key", "useMutation({ mutationKey: ['a'] });"],
    ["a shorthand outside api/", "const queryKey = ['a']; useQuery({ queryKey });"],
  ])("reports %s", (_name, text) => {
    expect(violations("layout/Example.tsx", text)).toHaveLength(1);
  });

  it.each([
    ["a key from keys", "layout/Example.tsx", "useQuery({ queryKey: keys.ui.status });"],
    ["a key with a value", "layout/Example.tsx", "useQuery({ queryKey: keys.heinzel.show(name) });"],
    ["a mutation key", "layout/Example.tsx", "useMutation({ mutationKey: keys.system.plugin.change });"],
    ["a cache filter object", "layout/Example.tsx", "client.setQueriesData({ queryKey: keys.ui.all }, f);"],
    ["a parameter under api/", "api/example.ts", "const read = (key: Key) => useQuery({ queryKey: key });"],
  ])("accepts %s", (_name, path, text) => {
    expect(violations(path, text)).toEqual([]);
  });

  it("does not accept a parameter as a key outside api/", () => {
    expect(violations("layout/Example.tsx", "const read = (key: Key) => useQuery({ queryKey: key });")).toHaveLength(1);
  });

  it("writes no key literal under api/", () => {
    expect([...failing()].filter(([path]) => path.startsWith("api/"))).toEqual([]);
  });

  it("lists every file that still writes its own keys, and only those", () => {
    const found = failing();
    expect([...found.keys()].filter((path) => !(path in NOT_CONVERTED))).toEqual([]);
    expect(Object.keys(NOT_CONVERTED).filter((path) => !found.has(path))).toEqual([]);
  });

  it("gives every listed file a reason and lists nothing under api/", () => {
    expect(Object.entries(NOT_CONVERTED).filter(([, reason]) => reason.trim().length < 10)).toEqual([]);
    expect(Object.keys(NOT_CONVERTED).filter((path) => path.startsWith("api/"))).toEqual([]);
  });
});

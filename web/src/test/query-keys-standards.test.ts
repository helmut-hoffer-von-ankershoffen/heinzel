// Query and mutation keys have one home, `api/keys.ts` (see the web construction ADR): outside it a key is read from
// `keys`, never written as an array, a spread, a local constant or an old alias such as `daemonStatusKey`.
// NOT_CONVERTED only shrinks: every entry needs a reason, a listed file never gains a site, and an entry whose file
// now passes must be deleted. Lower `sites` when you convert some of a file's keys.
import { readdirSync, readFileSync } from "node:fs";
import { join, relative, sep } from "node:path";
import ts from "typescript";
import { describe, expect, it } from "vitest";
import { keys } from "@/api/keys";

const SRC = join(__dirname, "..");
const KEY_PROPERTIES = new Set(["queryKey", "mutationKey"]);
const KEY_FIRST_ARGUMENT = new Set([
  "getQueryData",
  "setQueryData",
  "getQueryState",
  "setQueriesData",
  "getQueriesData",
  "setQueryDefaults",
  "getQueryDefaults",
  "setMutationDefaults",
  "getMutationDefaults",
]);

const NOT_CONVERTED: Record<string, { sites: number; reason: string }> = {
  "about/AboutDialog.tsx": { sites: 1, reason: "slice 3: about" },
  "about/RecentClients.tsx": { sites: 2, reason: "slice 3: about" },
  "bookmarks/queries.ts": { sites: 2, reason: "slice 3: bookmarks" },
  "chat/DurableSession.tsx": { sites: 34, reason: "slice 2: chat" },
  "chat/HeinzelActions.tsx": { sites: 2, reason: "slice 2: chat" },
  "chat/MeetHeinzel.tsx": { sites: 3, reason: "slice 2: chat" },
  "chat/UncertainTurnRecovery.tsx": { sites: 1, reason: "slice 2: chat" },
  "components/Contributions.tsx": { sites: 11, reason: "slice 3: components" },
  "components/HiddenWidgets.tsx": { sites: 4, reason: "slice 3: components" },
  "components/OperationDialog.tsx": { sites: 3, reason: "slice 3: components" },
  "features/runtime/LifecycleSection.tsx": { sites: 3, reason: "slice 3: features" },
  "features/runtime/UpdateStatus.tsx": { sites: 4, reason: "slice 3: features" },
  "features/runtime/updates/AutoUpdate.tsx": { sites: 2, reason: "slice 3: features" },
  "features/runtime/updates/PluginUnpin.tsx": { sites: 1, reason: "slice 3: features" },
  "features/runtime/updates/autoUpdateApi.ts": { sites: 2, reason: "slice 3: features" },
  "heinzel/HeinzelPage.tsx": { sites: 1, reason: "slice 3: heinzel" },
  "heinzel/PersonalHeinzels.tsx": { sites: 9, reason: "slice 3: heinzel" },
  "heinzel/page/LookSection.tsx": { sites: 4, reason: "slice 3: heinzel" },
  "heinzel/page/MissionSection.tsx": { sites: 1, reason: "slice 3: heinzel" },
  "heinzel/useNoticeLook.ts": { sites: 1, reason: "slice 3: heinzel" },
  "layout/AiAccessSetting.tsx": { sites: 2, reason: "slice 3: layout" },
  "layout/CalendarPanel.tsx": { sites: 2, reason: "slice 3: layout" },
  "layout/CalendarSummary.tsx": { sites: 1, reason: "slice 3: layout" },
  "layout/ChannelStatement.tsx": { sites: 1, reason: "slice 3: layout" },
  "layout/ConnectorSignIn.tsx": { sites: 6, reason: "slice 3: layout" },
  "layout/DurableHeinzelStatus.tsx": { sites: 1, reason: "slice 3: layout" },
  "layout/FromClaudeSection.tsx": { sites: 3, reason: "slice 3: layout" },
  "layout/PluginsPending.tsx": { sites: 2, reason: "slice 3: layout" },
  "layout/PluginsSection.tsx": { sites: 4, reason: "slice 3: layout" },
  "layout/StatusBar.tsx": { sites: 1, reason: "slice 3: layout" },
  "layout/TopBar.tsx": { sites: 2, reason: "slice 3: layout" },
  "layout/agenda.ts": { sites: 1, reason: "slice 3: layout" },
  "notifications/ChatChannelSettings.tsx": { sites: 2, reason: "slice 3: notifications" },
  "onboarding/OnboardingWizard.tsx": { sites: 3, reason: "slice 3: onboarding" },
  "pages/Contracts.tsx": { sites: 1, reason: "slice 3: pages" },
  "pages/graph/GraphView.tsx": { sites: 1, reason: "slice 3: pages" },
  "plugins/Views.tsx": { sites: 4, reason: "slice 3: plugins" },
  "sound/SoundEngine.tsx": { sites: 1, reason: "slice 3: sound" },
  "sound/queries.ts": { sites: 10, reason: "slice 3: sound" },
  "splash/Splash.tsx": { sites: 1, reason: "slice 3: splash" },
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

/** A `keys` path resolved against the real object: an array leaf, a function leaf, a branch, or nothing. */
function resolve(node: ts.Expression): unknown {
  if (ts.isIdentifier(node)) return node.text === "keys" ? keys : undefined;
  // `keys["workspace-version"]`: a quoted entry name reads like a property, never a computed one.
  const name = ts.isPropertyAccessExpression(node)
    ? node.name.text
    : ts.isElementAccessExpression(node) && ts.isStringLiteral(node.argumentExpression)
      ? node.argumentExpression.text
      : undefined;
  if (name === undefined) return undefined;
  const base = resolve((node as ts.PropertyAccessExpression | ts.ElementAccessExpression).expression);
  if (base === null || typeof base !== "object" || Array.isArray(base)) return undefined;
  return Object.hasOwn(base, name) ? (base as Record<string, unknown>)[name] : undefined;
}

/** A path that ends on an array leaf, or on a function leaf called exactly once: nothing chained after it. */
function isKeysEntry(node: ts.Expression): boolean {
  if (ts.isCallExpression(node)) return typeof resolve(node.expression) === "function";
  return Array.isArray(resolve(node));
}

function isParameterOfEnclosingFunction(name: ts.Identifier): boolean {
  for (let at: ts.Node | undefined = name.parent; at; at = at.parent) {
    if (ts.isFunctionLike(at) && at.parameters.some((parameter) => parameter.name.getText() === name.text)) return true;
  }
  return false;
}

/** Whether the file reads `keys` from `@/api/keys` (or `./keys` under api/) and binds that name nowhere else. */
function importsKeys(file: ts.SourceFile, inApi: boolean): boolean {
  let imported = false;
  let shadowed = false;
  const visit = (node: ts.Node) => {
    if (ts.isImportSpecifier(node) && node.name.text === "keys") {
      const from = (node.parent.parent.parent.moduleSpecifier as ts.StringLiteral).text;
      const home = from === "@/api/keys" || (inApi && from === "./keys");
      if (home && !node.propertyName && !node.isTypeOnly) imported = true;
      else shadowed = true;
    } else if (
      (ts.isVariableDeclaration(node) ||
        ts.isParameter(node) ||
        ts.isBindingElement(node) ||
        ts.isFunctionDeclaration(node) ||
        ts.isFunctionExpression(node) ||
        ts.isClassDeclaration(node) ||
        ts.isClassExpression(node) ||
        ts.isEnumDeclaration(node) ||
        ts.isModuleDeclaration(node) ||
        ts.isImportEqualsDeclaration(node) ||
        ts.isImportClause(node) ||
        ts.isNamespaceImport(node)) &&
      node.name &&
      ts.isIdentifier(node.name) &&
      node.name.text === "keys"
    )
      shadowed = true;
    ts.forEachChild(node, visit);
  };
  visit(file);
  return imported && !shadowed;
}

/** A property's name as written, also when quoted or computed from a string (`["queryKey"]`); "" otherwise. */
function propertyName(name: ts.PropertyName): string {
  if (ts.isComputedPropertyName(name)) return literalText(name.expression);
  return ts.isIdentifier(name) || ts.isPrivateIdentifier(name) ? name.text : literalText(name);
}

function literalText(node: ts.Node): string {
  if (ts.isParenthesizedExpression(node)) return literalText(node.expression);
  return ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) ? node.text : "";
}

/** The key property an assignment writes, as in `options.queryKey = ...` or `options["queryKey"] = ...`. */
function assignedKey(node: ts.BinaryExpression): boolean {
  const kind = node.operatorToken.kind;
  if (kind < ts.SyntaxKind.FirstAssignment || kind > ts.SyntaxKind.LastAssignment) return false;
  const target = node.left;
  if (ts.isPropertyAccessExpression(target)) return KEY_PROPERTIES.has(target.name.text);
  return ts.isElementAccessExpression(target) && KEY_PROPERTIES.has(literalText(target.argumentExpression));
}

/** Every key written somewhere other than `keys`, as `path:line`. */
function violations(path: string, text: string): string[] {
  const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const inApi = path.startsWith("api/");
  const fromKeys = importsKeys(file, inApi);
  // Under api/ a parameter may carry a key in: a helper's callers are then not checked here (no such helper today).
  const allowed = (node: ts.Expression) =>
    (fromKeys && isKeysEntry(node)) || (inApi && ts.isIdentifier(node) && isParameterOfEnclosingFunction(node));
  const found: string[] = [];
  const report = (node: ts.Node) =>
    found.push(`${path}:${file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1}`);
  const visit = (node: ts.Node) => {
    if (ts.isPropertyAssignment(node) && KEY_PROPERTIES.has(propertyName(node.name))) {
      if (!allowed(node.initializer)) report(node.initializer);
    } else if (ts.isShorthandPropertyAssignment(node) && KEY_PROPERTIES.has(node.name.text)) {
      if (!allowed(node.name)) report(node);
    } else if (ts.isBinaryExpression(node) && assignedKey(node)) {
      if (!allowed(node.right)) report(node.right);
    } else if (ts.isCallExpression(node) && node.arguments.length > 0) {
      const callee = node.expression;
      const name = ts.isPropertyAccessExpression(callee)
        ? callee.name.text
        : ts.isIdentifier(callee)
          ? callee.text
          : "";
      const first = node.arguments[0];
      if (KEY_FIRST_ARGUMENT.has(name) && first && !ts.isObjectLiteralExpression(first) && !allowed(first))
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

const IMPORT = 'import { keys } from "@/api/keys";';

describe("query keys standard", () => {
  it.each([
    ["an array literal", `${IMPORT} useQuery({ queryKey: ['a'] });`],
    ["a spread into an array", `${IMPORT} useQuery({ queryKey: [...keys.ui.all, 'b'] });`],
    ["an array method on a key", `${IMPORT} useQuery({ queryKey: keys.ui.all.concat(['b']) });`],
    ["a slice of a key", `${IMPORT} useQuery({ queryKey: keys.system.plugin.list.slice(1) });`],
    ["a function key not called", `${IMPORT} useQuery({ queryKey: keys.heinzel.show });`],
    ["a branch, not a key", `${IMPORT} useQuery({ queryKey: keys.system.plugin });`],
    ["an unknown path", `${IMPORT} useQuery({ queryKey: keys.ui.nothing });`],
    ["a local keys object", "const keys = { a: ['a'] }; useQuery({ queryKey: keys.a });"],
    ["keys that are not imported", "useQuery({ queryKey: keys.ui.status });"],
    [
      "an imported keys shadowed in the file",
      `${IMPORT} const onKey = () => { const keys = { ui: { status: ['a'] } }; useQuery({ queryKey: keys.ui.status }); };`,
    ],
    ["keys from another module", "import { keys } from '@/lib/keys'; useQuery({ queryKey: keys.ui.status });"],
    [
      "a renamed import",
      "import { keys as k } from '@/api/keys'; const keys = k; useQuery({ queryKey: keys.ui.status });",
    ],
    ["a local constant", "const KEY = ['a'] as const; useQuery({ queryKey: KEY });"],
    ["an old alias", "import { daemonStatusKey } from '@/api/daemon'; useQuery({ queryKey: daemonStatusKey });"],
    ["a literal cache write", "client.setQueryData(['a'], 1);"],
    ["a literal mutation key", "useMutation({ mutationKey: ['a'] });"],
    ["a quoted property name", "useQuery({ 'queryKey': ['a'] });"],
    ["literal query defaults", "client.setQueryDefaults(['a'], {});"],
    ["a literal query defaults read", "client.getQueryDefaults(['a']);"],
    ["literal mutation defaults", "client.setMutationDefaults(['a'], {});"],
    ["a literal mutation defaults read", "client.getMutationDefaults(['a']);"],
    ["a shorthand outside api/", "const queryKey = ['a']; useQuery({ queryKey });"],
    ["a computed entry name", `${IMPORT} const at = "ui"; useQuery({ queryKey: keys[at].status });`],
    ["a computed property name", "useQuery({ ['queryKey']: ['a'] });"],
    ["a computed template name", "useQuery({ [`mutationKey`]: ['a'] });"],
    ["an assigned key", "const o = {}; o.queryKey = ['a']; useQuery(o);"],
    ["an assigned key by element", "const o = {}; o['mutationKey'] = ['a']; useMutation(o);"],
    ["a key assigned only when unset", "const o = {}; o.queryKey ??= ['a']; useQuery(o);"],
    ["keys shadowed by an enum", `${IMPORT} enum keys { a } useQuery({ queryKey: keys.ui.status });`],
    [
      "keys shadowed by a function expression",
      `${IMPORT} const f = function keys() { useQuery({ queryKey: keys.ui.status }); };`,
    ],
    [
      "keys shadowed by a class expression",
      `${IMPORT} const C = class keys {}; useQuery({ queryKey: keys.ui.status });`,
    ],
    ["keys shadowed by a namespace", `${IMPORT} namespace keys {} useQuery({ queryKey: keys.ui.status });`],
    ["keys shadowed by an import alias", `${IMPORT} import keys = other.keys; useQuery({ queryKey: keys.ui.status });`],
  ])("reports %s", (_name, text) => {
    expect(violations("layout/Example.tsx", text)).toHaveLength(1);
  });

  it.each([
    ["a key from keys", "layout/Example.tsx", `${IMPORT} useQuery({ queryKey: keys.ui.status });`],
    ["a key with a value", "layout/Example.tsx", `${IMPORT} useQuery({ queryKey: keys.heinzel.show(name) });`],
    ["a mutation key", "layout/Example.tsx", `${IMPORT} useMutation({ mutationKey: keys.system.plugin.change });`],
    ["a quoted entry name", "layout/Example.tsx", `${IMPORT} useQuery({ queryKey: keys["workspace-version"] });`],
    ["a quoted key from keys", "layout/Example.tsx", `${IMPORT} useQuery({ 'queryKey': keys.ui.status });`],
    ["a cache filter object", "layout/Example.tsx", `${IMPORT} client.setQueriesData({ queryKey: keys.ui.all }, f);`],
    ["query defaults by key", "layout/Example.tsx", `${IMPORT} client.setQueryDefaults(keys.ui.all, {});`],
    ["./keys under api/", "api/example.ts", "import { keys } from './keys'; useQuery({ queryKey: keys.ui.status });"],
    ["a parameter under api/", "api/example.ts", "const read = (key: Key) => useQuery({ queryKey: key });"],
    ["a computed name from keys", "layout/Example.tsx", `${IMPORT} useQuery({ ["queryKey"]: keys.ui.status });`],
    ["an assigned key from keys", "layout/Example.tsx", `${IMPORT} const o = {}; o.queryKey = keys.ui.status;`],
    ["an assignment to another property", "layout/Example.tsx", "const o = {}; o.queryFn = ['a'];"],
    ["a comparison with a key property", "layout/Example.tsx", "if (o.queryKey === ['a']) f();"],
  ])("accepts %s", (_name, path, text) => {
    expect(violations(path, text)).toEqual([]);
  });

  it("does not accept a parameter as a key outside api/", () => {
    expect(violations("layout/Example.tsx", "const read = (key: Key) => useQuery({ queryKey: key });")).toHaveLength(1);
  });

  it("does not accept ./keys outside api/", () => {
    const text = "import { keys } from './keys'; useQuery({ queryKey: keys.ui.status });";
    expect(violations("layout/Example.tsx", text)).toHaveLength(1);
  });

  it("writes no key literal under api/", () => {
    expect([...failing()].filter(([path]) => path.startsWith("api/"))).toEqual([]);
  });

  it("lists every file that still writes its own keys, and only those", () => {
    const found = failing();
    expect([...found.keys()].filter((path) => !(path in NOT_CONVERTED))).toEqual([]);
    expect(Object.keys(NOT_CONVERTED).filter((path) => !found.has(path))).toEqual([]);
  });

  it("lets no listed file write more keys of its own than the list records", () => {
    const found = failing();
    const grown = Object.entries(NOT_CONVERTED)
      .filter(([path, { sites }]) => (found.get(path)?.length ?? 0) > sites)
      .map(([path, { sites }]) => `${path}: ${found.get(path)?.length} sites, listed with ${sites}`);
    expect(grown).toEqual([]);
  });

  it("gives every listed file a reason and lists nothing under api/", () => {
    expect(Object.entries(NOT_CONVERTED).filter(([, { reason }]) => reason.trim().length < 10)).toEqual([]);
    expect(Object.keys(NOT_CONVERTED).filter((path) => path.startsWith("api/"))).toEqual([]);
  });
});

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
  "chat/DurableSession.tsx": { sites: 34, reason: "slice 2: chat" },
  "chat/HeinzelActions.tsx": { sites: 2, reason: "slice 2: chat" },
  "chat/UncertainTurnRecovery.tsx": { sites: 1, reason: "slice 2: chat" },
  "components/Contributions.tsx": { sites: 11, reason: "slice 3: components" },
  "components/HiddenWidgets.tsx": { sites: 4, reason: "slice 3: components" },
  "components/OperationDialog.tsx": { sites: 3, reason: "slice 3: components" },
  "features/runtime/LifecycleSection.tsx": { sites: 3, reason: "slice 3: features" },
  "features/runtime/UpdateStatus.tsx": { sites: 3, reason: "slice 3: features" },
  "features/runtime/updates/AutoUpdate.tsx": { sites: 2, reason: "slice 3: features" },
  "features/runtime/updates/PluginUnpin.tsx": { sites: 1, reason: "slice 3: features" },
  "features/runtime/updates/autoUpdateApi.ts": { sites: 2, reason: "slice 3: features" },
  "heinzel/HeinzelPage.tsx": { sites: 1, reason: "slice 3: heinzel" },
  "heinzel/page/LookSection.tsx": { sites: 4, reason: "slice 3: heinzel" },
  "heinzel/page/MissionSection.tsx": { sites: 1, reason: "slice 3: heinzel" },
  "heinzel/useNoticeLook.ts": { sites: 1, reason: "slice 3: heinzel" },
  "layout/AiAccessSetting.tsx": { sites: 2, reason: "slice 3: layout" },
  "layout/CalendarSummary.tsx": { sites: 1, reason: "slice 3: layout" },
  "layout/ConnectorSignIn.tsx": { sites: 6, reason: "slice 3: layout" },
  "layout/DurableHeinzelStatus.tsx": { sites: 1, reason: "slice 3: layout" },
  "layout/FromClaudeSection.tsx": { sites: 3, reason: "slice 3: layout" },
  "layout/PluginsPending.tsx": { sites: 2, reason: "slice 3: layout" },
  "layout/PluginsSection.tsx": { sites: 4, reason: "slice 3: layout" },
  "layout/StatusBar.tsx": { sites: 1, reason: "slice 3: layout" },
  "layout/agenda.ts": { sites: 1, reason: "slice 3: layout" },
  "notifications/ChatChannelSettings.tsx": { sites: 2, reason: "slice 3: notifications" },
  "onboarding/OnboardingWizard.tsx": { sites: 3, reason: "slice 3: onboarding" },
  "pages/Contracts.tsx": { sites: 1, reason: "slice 3: pages" },
  "pages/graph/GraphView.tsx": { sites: 1, reason: "slice 3: pages" },
  "plugins/Views.tsx": { sites: 4, reason: "slice 3: plugins" },
  "sound/SoundEngine.tsx": { sites: 1, reason: "slice 3: sound" },
  "sound/queries.ts": { sites: 10, reason: "slice 3: sound" },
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

/** Whether a declaration binds `name`, also inside a destructuring pattern. */
function binds(name: ts.BindingName, text: string): boolean {
  if (ts.isIdentifier(name)) return name.text === text;
  return name.elements.some((element) => !ts.isOmittedExpression(element) && binds(element.name, text));
}

/** Whether `name` is a parameter of an enclosing function, and no nearer block declares a local of that name. */
function isParameterOfEnclosingFunction(name: ts.Identifier): boolean {
  for (let at: ts.Node | undefined = name.parent; at; at = at.parent) {
    if (ts.isFunctionLike(at)) return at.parameters.some((parameter) => binds(parameter.name, name.text));
    if (ts.isCatchClause(at) && at.variableDeclaration && binds(at.variableDeclaration.name, name.text)) return false;
    const statements = ts.isBlock(at) || ts.isSourceFile(at) || ts.isCaseClause(at) ? at.statements : [];
    const local = statements.some(
      (statement) =>
        ts.isVariableStatement(statement) &&
        statement.declarationList.declarations.some((declaration) => binds(declaration.name, name.text)),
    );
    if (local) return false;
  }
  return false;
}

/** How the file binds `keys`: read from `@/api/keys` (or `./keys` under api/) only, not at all, or (also) otherwise. */
function importsKeys(file: ts.SourceFile, inApi: boolean): "imported" | "missing" | "shadowed" {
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
  return shadowed ? "shadowed" : imported ? "imported" : "missing";
}

/** The expression under parentheses, `as`, `satisfies`, `!` and the comma operator's left operands. */
function unwrap(node: ts.Expression): ts.Expression {
  if (
    ts.isParenthesizedExpression(node) ||
    ts.isAsExpression(node) ||
    ts.isSatisfiesExpression(node) ||
    ts.isNonNullExpression(node) ||
    ts.isTypeAssertionExpression(node)
  )
    return unwrap(node.expression);
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.CommaToken) return unwrap(node.right);
  return node;
}

/** The strings an expression can stand for: a literal, a `+` of such, or a `const` of one in the file. */
function texts(node: ts.Expression, file: ts.SourceFile, depth = 0): string[] {
  const bare = unwrap(node);
  if (depth > 8) return [];
  if (ts.isStringLiteral(bare) || ts.isNoSubstitutionTemplateLiteral(bare)) return [bare.text];
  if (ts.isBinaryExpression(bare) && bare.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    const right = texts(bare.right, file, depth + 1);
    return texts(bare.left, file, depth + 1).flatMap((left) => right.map((text) => left + text));
  }
  if (!ts.isIdentifier(bare)) return [];
  const found: string[] = [];
  const visit = (at: ts.Node) => {
    if (
      ts.isVariableDeclaration(at) &&
      ts.isIdentifier(at.name) &&
      at.name.text === bare.text &&
      at.initializer &&
      (ts.getCombinedNodeFlags(at) & ts.NodeFlags.Const) !== 0
    )
      found.push(...texts(at.initializer, file, depth + 1));
    ts.forEachChild(at, visit);
  };
  visit(file);
  return found;
}

const isKeyName = (node: ts.Expression, file: ts.SourceFile) => texts(node, file).some((t) => KEY_PROPERTIES.has(t));

/** Whether a property's name, as written, quoted or computed (`["queryKey"]`, `[K]`, `["query" + "Key"]`), is a key. */
function isKeyProperty(name: ts.PropertyName, file: ts.SourceFile): boolean {
  if (ts.isComputedPropertyName(name)) return isKeyName(name.expression, file);
  if (ts.isIdentifier(name) || ts.isPrivateIdentifier(name)) return KEY_PROPERTIES.has(name.text);
  return ts.isStringLiteral(name) && KEY_PROPERTIES.has(name.text);
}

/** The member a reference names: `f`, `o.f`, `o["f"]` or `o[F]` with a constant `F`. */
function memberNames(node: ts.Expression, file: ts.SourceFile): string[] {
  const bare = unwrap(node);
  if (ts.isIdentifier(bare)) return [bare.text];
  if (ts.isPropertyAccessExpression(bare)) return [bare.name.text];
  return ts.isElementAccessExpression(bare) ? texts(bare.argumentExpression, file) : [];
}

/** Whether a reference writes a key property: `o.queryKey`, `o["queryKey"]` or `o[K]` with a constant `K`. */
function isKeyTarget(node: ts.Expression, file: ts.SourceFile): boolean {
  const bare = unwrap(node);
  return (
    (ts.isPropertyAccessExpression(bare) || ts.isElementAccessExpression(bare)) &&
    memberNames(bare, file).some((name) => KEY_PROPERTIES.has(name))
  );
}

/** The references a destructuring assignment writes to: `[o.queryKey] = ...`, `({ a: o.queryKey } = ...)`. */
function patternTargets(node: ts.Expression): ts.Expression[] {
  const bare = unwrap(node);
  const target = (element: ts.Expression): ts.Expression[] => {
    const inner = ts.isSpreadElement(element) ? element.expression : element;
    const plain =
      ts.isBinaryExpression(inner) && inner.operatorToken.kind === ts.SyntaxKind.EqualsToken ? inner.left : inner;
    return ts.isArrayLiteralExpression(unwrap(plain)) || ts.isObjectLiteralExpression(unwrap(plain))
      ? patternTargets(plain)
      : [plain];
  };
  if (ts.isArrayLiteralExpression(bare)) return bare.elements.flatMap(target);
  if (!ts.isObjectLiteralExpression(bare)) return [];
  return bare.properties.flatMap((property) =>
    ts.isPropertyAssignment(property)
      ? target(property.initializer)
      : ts.isSpreadAssignment(property)
        ? target(property.expression)
        : [],
  );
}

const isAssignment = (node: ts.BinaryExpression) =>
  node.operatorToken.kind >= ts.SyntaxKind.FirstAssignment && node.operatorToken.kind <= ts.SyntaxKind.LastAssignment;

/** The key a cache call passes, also through `.call`, `.apply` or `(0, f)`; undefined for any other call. */
function cacheKeyArgument(node: ts.CallExpression, file: ts.SourceFile): ts.Expression | undefined {
  let callee = unwrap(node.expression);
  let args: readonly ts.Expression[] = node.arguments;
  const via = ts.isPropertyAccessExpression(callee) ? callee.name.text : "";
  if (via === "call" || via === "apply") {
    const inner = (callee as ts.PropertyAccessExpression).expression;
    if (memberNames(inner, file).some((name) => KEY_FIRST_ARGUMENT.has(name))) {
      callee = unwrap(inner);
      const list = args[1];
      if (via === "call") args = args.slice(1);
      else if (list && ts.isArrayLiteralExpression(list)) args = list.elements;
      else return list ?? node; // a key list that cannot be read here
    }
  }
  if (!memberNames(callee, file).some((name) => KEY_FIRST_ARGUMENT.has(name))) return undefined;
  const first = args[0];
  return first && !ts.isObjectLiteralExpression(unwrap(first)) ? first : undefined;
}

type Reflected = { value: ts.Expression; always: boolean };

/** A key written by reflection: `Object.defineProperty(o, "queryKey", d)` (never allowed) or `Reflect.set(o, K, v)`. */
function reflectedKey(node: ts.CallExpression, file: ts.SourceFile): Reflected | undefined {
  const callee = unwrap(node.expression);
  if (!ts.isPropertyAccessExpression(callee) || !ts.isIdentifier(callee.expression)) return undefined;
  const call = `${callee.expression.text}.${callee.name.text}`;
  const [, name, value] = node.arguments;
  if (!name || !value || !isKeyName(name, file)) return undefined;
  if (call === "Reflect.set") return { value, always: false };
  if (call === "Object.defineProperty" || call === "Reflect.defineProperty") return { value, always: true };
  return undefined;
}

const SHADOWED = " (keys is bound again in this file, so no key here counts as read from api/keys)";

/** Every key written somewhere other than `keys`, as `path:line`. */
function violations(path: string, text: string): string[] {
  const file = ts.createSourceFile(path, text, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const inApi = path.startsWith("api/");
  const binding = importsKeys(file, inApi);
  // Under api/ a parameter may carry a key in: a helper's callers are then not checked here (no such helper today).
  const allowed = (node: ts.Expression) => {
    const bare = unwrap(node);
    return (
      (binding === "imported" && isKeysEntry(bare)) ||
      (inApi && ts.isIdentifier(bare) && isParameterOfEnclosingFunction(bare))
    );
  };
  const found: string[] = [];
  const suffix = binding === "shadowed" ? SHADOWED : "";
  const report = (node: ts.Node) =>
    found.push(`${path}:${file.getLineAndCharacterOfPosition(node.getStart(file)).line + 1}${suffix}`);
  const visit = (node: ts.Node): void => {
    if (ts.isPropertyAssignment(node) && isKeyProperty(node.name, file)) {
      if (!allowed(node.initializer)) report(node.initializer);
    } else if (ts.isShorthandPropertyAssignment(node) && KEY_PROPERTIES.has(node.name.text)) {
      if (!allowed(node.name)) report(node);
    } else if (ts.isGetAccessor(node) && isKeyProperty(node.name, file)) {
      report(node); // a getter hides the key it returns
    } else if (ts.isBinaryExpression(node) && isAssignment(node)) {
      const left = unwrap(node.left);
      if (ts.isArrayLiteralExpression(left) || ts.isObjectLiteralExpression(left)) {
        // A destructuring assignment: its pattern only reads, except where it writes into a key property.
        for (const target of patternTargets(left)) if (isKeyTarget(target, file)) report(target);
        visit(node.right);
        return;
      }
      if (isKeyTarget(left, file) && !allowed(node.right)) report(node.right);
    } else if (ts.isCallExpression(node)) {
      const key = cacheKeyArgument(node, file);
      if (key && !allowed(key)) report(key);
      const reflected = reflectedKey(node, file);
      if (reflected && (reflected.always || !allowed(reflected.value))) report(reflected.value);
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
    ["a computed name from a constant", "const K = 'queryKey'; useQuery({ [K]: ['a'] });"],
    ["a computed name by concatenation", "useQuery({ ['query' + 'Key']: ['a'] });"],
    ["an element assignment by a constant", "const K = 'queryKey'; const o = {}; o[K] = ['a']; useQuery(o);"],
    ["a getter key", "useQuery({ get queryKey() { return ['a']; } });"],
    ["a cache call by element access", "client['setQueryData'](['a'], 1);"],
    ["a cache call through .call", "client.setQueryData.call(client, ['a'], 1);"],
    ["a cache call through .apply", "client.setQueryData.apply(client, [['a'], 1]);"],
    ["a cache call through .apply with a list", "client.setQueryData.apply(client, args);"],
    ["a cache call through a comma", "(0, client.setQueryData)(['a'], 1);"],
    ["a key defined as a property", "const o = {}; Object.defineProperty(o, 'queryKey', { value: ['a'] });"],
    ["a key set by Reflect", "const o = {}; Reflect.set(o, 'queryKey', ['a']); useQuery(o);"],
    ["a key written by array destructuring", "const o = {}; [o.queryKey] = [['a']]; useQuery(o);"],
    ["a key written by object destructuring", "const o = {}; ({ a: o.mutationKey } = x); useMutation(o);"],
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
    ["a parenthesized key", "layout/Example.tsx", `${IMPORT} useQuery({ queryKey: (keys.ui.status) });`],
    [
      "a key that satisfies a type",
      "layout/Example.tsx",
      `${IMPORT} useQuery({ queryKey: keys.ui.status satisfies readonly unknown[] });`,
    ],
    ["a destructuring read of a key", "layout/Example.tsx", "let queryKey; ({ queryKey } = query.options);"],
    ["a renamed destructuring read", "layout/Example.tsx", "let k; ({ queryKey: k } = query.options);"],
    ["a Reflect.set of a key from keys", "layout/Example.tsx", `${IMPORT} Reflect.set(o, "queryKey", keys.ui.status);`],
    [
      "a cache call through .call with a key from keys",
      "layout/Example.tsx",
      `${IMPORT} client.setQueryData.call(client, keys.ui.all, 1);`,
    ],
  ])("accepts %s", (_name, path, text) => {
    expect(violations(path, text)).toEqual([]);
  });

  it("does not accept a parameter as a key outside api/", () => {
    expect(violations("layout/Example.tsx", "const read = (key: Key) => useQuery({ queryKey: key });")).toHaveLength(1);
  });

  it("does not accept a parameter under api/ that a nearer local shadows", () => {
    const text = "function f(key) { { const key = ['a']; useQuery({ queryKey: key }); } }";
    expect(violations("api/example.ts", text)).toHaveLength(1);
  });

  it("says that a second keys binding fails every site of the file", () => {
    const text = `${IMPORT} function g(o) { const keys = Object.keys(o); return keys; } useQuery({ queryKey: keys.ui.status });`;
    expect(violations("layout/Example.tsx", text)).toEqual([`layout/Example.tsx:1${SHADOWED}`]);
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
    expect([...found].filter(([path]) => !(path in NOT_CONVERTED))).toEqual([]);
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

  it("names no key twice: the later one would win, and whoever meant the other reads or stops the wrong thing", () => {
    const file = ts.createSourceFile("keys.ts", readFileSync(join(SRC, "api/keys.ts"), "utf8"), ts.ScriptTarget.Latest);
    const twice: string[] = [];
    const visit = (node: ts.Node) => {
      if (ts.isObjectLiteralExpression(node)) {
        const names = node.properties.map((property) => property.name?.getText(file).replace(/["']/g, ""));
        twice.push(...names.filter((name, at) => name !== undefined && names.indexOf(name) !== at).map(String));
      }
      ts.forEachChild(node, visit);
    };
    visit(file);
    expect(twice).toEqual([]);
  });
});

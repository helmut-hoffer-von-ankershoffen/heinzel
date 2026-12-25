// A fixture view for tests/e2e/pull_refresh_test.py: a page of a plugin that knows nothing of pulling. It shows how often
// its source was read, a strip that goes sideways, a field, and as many lines as the source says.
// No bundler: React comes from the SDK.
export default function createView(sdk) {
  const h = sdk.React.createElement;
  const box = { border: "1px solid var(--color-border)", borderRadius: 12, padding: 14, marginTop: 10 };
  const card = { ...box, flex: "0 0 150px", height: 84, marginTop: 0 };
  return function PullPage({ data }) {
    if (!data) return null;
    return h(
      "section",
      { "aria-label": data.title, style: { padding: 14 } },
      h("h2", { style: { fontSize: 20, fontWeight: 600 } }, data.title),
      h("p", { id: "reads", style: box }, `Read ${data.reads} times`),
      h(
        "div",
        { id: "strip", style: { display: "flex", gap: 10, overflowX: "auto", marginTop: 10 } },
        ["Paris", "Oslo", "Rome", "Lima", "Cairo", "Quito", "Delhi", "Accra"].map((name) => h("div", { key: name, style: card }, name)),
      ),
      h("input", { "aria-label": "Note", placeholder: "Note", style: { ...box, width: "100%", fontSize: 16 } }),
      Array.from({ length: data.lines }, (_, line) => h("p", { key: line, style: box }, `Line ${line + 1}`)),
    );
  };
}

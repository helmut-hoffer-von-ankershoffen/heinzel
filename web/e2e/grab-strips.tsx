// Core's card with several views and a plugin's own strip, which sets its snapping inline, as heinzel-sm does.
import { type CSSProperties, useState } from "react";
import { createRoot } from "react-dom/client";
import { ViewSwitcher } from "../src/components/WidgetViews";
import { grabStrips } from "../src/lib/grabStrips";
import "../src/index.css";

const PAGES = ["First", "Second", "Third"];
const pressed: string[] = [];
Object.assign(globalThis, { pressed });

function Page({ name }: Readonly<{ name: string }>) {
  return (
    <div className="p-4">
      <p data-words="">Words of page {name}</p>
      <button type="button" className="rounded border px-3 py-2" onClick={() => pressed.push(name)}>
        Press {name}
      </button>
      <a href="#elsewhere" className="ml-4 underline">
        Read about page {name}
      </a>
    </div>
  );
}

function Core() {
  const [index, choose] = useState(0);
  const views = PAGES.map((name) => ({ id: name.toLowerCase(), label: name, widget: name }));
  return (
    <section id="core" className="rounded-xl border bg-card p-4">
      <ViewSwitcher title="A card of Core" views={views} index={index} choose={choose}>
        {(name: string) => <Page name={name} />}
      </ViewSwitcher>
    </section>
  );
}

function Plugin() {
  const strip: CSSProperties = { display: "flex", overflowX: "auto", scrollSnapType: "x mandatory", gap: "1rem" };
  return (
    <section id="plugin" className="rounded-xl border bg-card p-4">
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: a scrolling area has to be reachable by keyboard */}
      <div data-view-strip="" tabIndex={0} style={strip}>
        {PAGES.map((name) => (
          <div key={name} style={{ flex: "0 0 100%", minWidth: 0, scrollSnapAlign: "start" }}>
            <Page name={name} />
          </div>
        ))}
      </div>
    </section>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
grabStrips();
createRoot(root).render(
  <main className="mx-auto grid max-w-xl gap-6 p-8">
    <h1>Strips</h1>
    <Core />
    <Plugin />
  </main>,
);

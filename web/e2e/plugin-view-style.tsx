// Mount a plugin view with a stylesheet the page holds back, as Core's panel does: the view opens before its data
// and must paint, tick and show its data while the sheet is still loading (kmc9s).
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { InstalledView, type ViewEntry, type ViewProps } from "../src/plugins/Views";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const entry: ViewEntry = {
  id: "fixture:styled",
  title: "Styled",
  fallback: "Styled is unavailable; use the CLI.",
  slot: "panel",
  order: 0,
  refresh: 60,
  abi: 1,
  section: null,
  route: null,
  bundle: "/plugin-assets/fixture/view/digest/index.js",
  styles: ["/plugin-assets/fixture/view/digest/style.css"],
  actions: {},
  source: { path: "/fixture/zones", method: "GET", query: {} },
  problem: null,
};

/** Like the world clock: data arrives after mount, a timer ticks every 100 ms. */
function Styled({ data, loading }: ViewProps) {
  const [ticks, setTicks] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTicks((count) => count + 1), 100);
    return () => clearInterval(timer);
  }, []);
  const zones = (data as string[] | undefined) ?? [];
  return (
    <section aria-label="Styled view" className="fixture-styled" data-ticks={ticks}>
      <p>{loading ? "Waiting for zones" : `Zones: ${zones.join(", ")}`}</p>
    </section>
  );
}

const client = queryClient();
// The factory is known, so the test is about the sheet alone, not about importing a bundle.
client.setQueryData(["view-factory", entry.id, entry.bundle], () => Styled);
const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={client}>
    <MemoryRouter>
      <InstalledView entry={entry} onClose={() => undefined} />
    </MemoryRouter>
  </Providers>,
);

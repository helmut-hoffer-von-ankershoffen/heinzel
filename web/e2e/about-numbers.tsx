// Mount the real Today cards, a panel with tabs and the footer with production styles: some say where their numbers
// come from, one says nothing. `?mode=dark` turns dark mode on before the first paint. The journey answers every call.
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { StatusItems, TodayWidgets } from "../src/components/Contributions";
import { WorkspacePanels } from "../src/layout/WorkspacePanels";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const dark = new URLSearchParams(location.search).get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";

const panels = [
  {
    id: "stock",
    title: "Stock",
    content: <p className="p-3 text-sm">240 books on the shelves.</p>,
    about: { where: "The shop's own stock list.", missing: "Books lent to friends." },
  },
  { id: "notes", title: "Notes", content: <p className="p-3 text-sm">Nothing yet.</p> },
];

function Panels() {
  const [active, setActive] = useState("stock");
  return <WorkspacePanels panels={panels} active={active} onSelect={setActive} />;
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <div className="flex min-h-screen flex-col bg-background text-foreground">
        <main className="mx-auto w-full max-w-6xl flex-1">
          <section aria-label="Today" className="@container px-4 pt-3 pb-4 sm:px-6">
            <h1 className="pb-3 font-semibold">Today</h1>
            <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))] gap-3">
              <TodayWidgets />
            </ul>
          </section>
          <aside aria-label="Shop" className="m-4 rounded-lg border border-border">
            <Panels />
          </aside>
        </main>
        <footer className="flex h-12 items-center gap-2 border-t-[0.5px] border-foreground/20 px-4 text-ui text-muted-foreground">
          <StatusItems slot="footer" />
        </footer>
      </div>
    </MemoryRouter>
  </Providers>,
);

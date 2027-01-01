// Mounts the real meeting surfaces with production styles: the app's calendar sidebar (desktop width and phone), the
// footer pane's compact cards, the Today tile and the menu bar window's page. `?surface=sidebar|footer|tile|window`,
// `&mode=light|dark`, `&width=<px>` for the window. Every API call is answered by e2e/meeting-cards.mjs.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { MeetingCards, MeetingProvider } from "../src/calendar/MeetingCards";
import { MeetingTile } from "../src/calendar/MeetingTile";
import { CalendarPanel } from "../src/layout/CalendarPanel";
import { MenuBarSections } from "../src/layout/MenuBarSections";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(window.location.search);
const surface = params.get("surface") ?? "sidebar";
if (params.get("mode") === "dark") document.documentElement.classList.add("dark");
const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
(window as unknown as { __qc: QueryClient }).__qc = client;
const width = params.get("width");

const view = () => {
  switch (surface) {
    case "footer":
      return (
        <section className="w-[min(24rem,100vw)] rounded-lg border border-border bg-card p-3" aria-label="Footer pane">
          <MeetingCards variant="compact" />
        </section>
      );
    case "tile":
      return (
        <section className="@container px-4 sm:px-6">
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))] gap-3">
            <MeetingTile onOpen={() => undefined} />
            <li data-neighbour="" className="rounded border border-border p-3">
              Next card
            </li>
          </ul>
        </section>
      );
    case "window":
      return (
        <div style={{ width: `${width ?? 650}px` }} className="bg-background">
          <MenuBarSections
            layout={{ meetings: ["meetings", "calendar"], plugins: ["clock:zones", "weather:forecast-today"] }}
          />
        </div>
      );
    default:
      return (
        <div className="flex h-screen">
          <div className="min-w-0 flex-1 p-4 text-sm text-muted-foreground max-sm:hidden">Today</div>
          <div className="h-full w-full border-l border-border bg-background sm:w-[400px]">
            <CalendarPanel onClose={() => undefined} />
          </div>
        </div>
      );
  }
};

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <QueryClientProvider client={client}>
    <MemoryRouter>
      <div className="min-h-screen bg-background text-foreground">
        {surface === "sidebar" || surface === "window" ? view() : <MeetingProvider>{view()}</MeetingProvider>}
      </div>
    </MemoryRouter>
  </QueryClientProvider>,
);

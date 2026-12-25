// Mount the real page of a Heinzel, what waits on Today (`?view=today`), its chat (`?view=chat`) or the first meeting
// (`?view=meet`), with production styles; `?mode=dark` turns
// dark mode on before the first paint. The page answers no API itself: the journey script fulfils every request.
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { DurableSession } from "../src/chat/DurableSession";
import { MeetHeinzel } from "../src/chat/MeetHeinzel";
import { TodayWidgets } from "../src/components/Contributions";
import { HeinzelPage } from "../src/heinzel/HeinzelPage";
import { useWaitingAsks, WaitingAsks } from "../src/heinzel/jobs/WaitingAsks";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";

function Today() {
  const { shown } = useWaitingAsks();
  return (
    <section aria-label="Today" className="@container mx-auto max-w-6xl px-4 pt-3 pb-4 sm:px-6">
      <h1 className="sr-only">Today</h1>
      <WaitingAsks shown={shown} />
      <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))] gap-3 empty:hidden">
        <TodayWidgets />
      </ul>
    </section>
  );
}

/** The chat stands in a narrow pane on a desk, too. */
const Chat = () => (
  <section aria-label="Chat" className="mx-auto flex h-screen max-w-xl flex-col">
    <DurableSession sessionId={params.get("heinzel") ?? "missing"} onClose={() => {}} />
  </section>
);

const Meet = () => (
  <section aria-label="Your first Heinzel" className="mx-auto max-w-xl p-4">
    <h1 className="sr-only">Your first Heinzel</h1>
    <MeetHeinzel onCreated={(id) => document.documentElement.setAttribute("data-made", id)} />
  </section>
);

const VIEWS: Record<string, string> = { today: "/", chat: "/heinzel", meet: "/meet" };

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter
      initialEntries={[VIEWS[params.get("view") ?? ""] ?? `/heinzel/${params.get("heinzel") ?? "missing"}`]}
    >
      <ThemeTokens />
      <div className="min-h-screen bg-background text-foreground">
        <Routes>
          <Route path="/" element={<Today />} />
          <Route path="/heinzel" element={<Chat />} />
          <Route path="/meet" element={<Meet />} />
          <Route path="/heinzel/:id" element={<HeinzelPage />} />
        </Routes>
      </div>
    </MemoryRouter>
  </Providers>,
);

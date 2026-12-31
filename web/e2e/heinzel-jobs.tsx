// Mount the address of a Heinzel, "Inside NAME" large, what waits on Today (`?view=today`), its chat (`?view=chat`), the first meeting
// (`?view=meet`) or the page of all of them (`?view=list`), with production styles; `?mode=dark` turns dark mode on
// before the first paint. The page answers no API itself: the journey script fulfils every request.
import type { ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { useSearchParams } from "@/lib/address";
import { Providers, queryClient } from "../src/app/providers";
import { DurableSession } from "../src/chat/DurableSession";
import { FirstHeinzel } from "../src/chat/FirstHeinzel";
import { InsideHost } from "../src/chat/inside/InsideHost";
import { TodayWidgets } from "../src/components/Contributions";
import { HeinzelPage } from "../src/heinzel/HeinzelPage";
import { useWaitingAsks, WaitingAsks } from "../src/heinzel/jobs/WaitingAsks";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import { Heinzelmaennchen } from "../src/pages/Heinzelmaennchen";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";

function Today() {
  const waiting = useWaitingAsks();
  return (
    <section aria-label="Today" className="@container mx-auto max-w-6xl px-4 pt-3 pb-4 sm:px-6">
      <h1 className="sr-only">Today</h1>
      <WaitingAsks {...waiting} />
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
  <section aria-label="Your first Heinzel" className="mx-auto flex h-screen max-w-xl flex-col">
    <h1 className="sr-only">Your first Heinzel</h1>
    <FirstHeinzel
      boxBeside={false}
      onClose={() => {}}
      onCreated={(id) => document.documentElement.setAttribute("data-made", id)}
    />
  </section>
);

/** The page, and the chat beside it once it is opened; on a phone it stands instead, on the whole screen as in the app. */
function Beside({ children }: { children: ReactNode }) {
  const [params, setParams] = useSearchParams();
  const chat = params.get("chat");
  return (
    <div className="flex">
      <div className={chat ? "hidden min-w-0 flex-1 sm:block" : "min-w-0 flex-1"}>{children}</div>
      {chat && (
        <section aria-label="Chat" className="flex h-screen w-full flex-col border-border sm:w-96 sm:border-l">
          <DurableSession sessionId={chat} onClose={() => setParams({})} />
        </section>
      )}
    </div>
  );
}

const VIEWS: Record<string, string> = { today: "/", chat: "/heinzel", meet: "/meet", list: "/list" };

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    {/* The app opens and closes a chat at once (useOpenChat, Shell). This router can't be told to for one step: it would
        close the chat when React has time, which may be after a press that opens it again, and shut it in one's face. */}
    <MemoryRouter
      useTransitions={false}
      initialEntries={[VIEWS[params.get("view") ?? ""] ?? `/heinzel/${params.get("heinzel") ?? "missing"}`]}
    >
      <ThemeTokens />
      <div className="min-h-screen bg-background text-foreground">
        <Routes>
          <Route path="/" element={<Today />} />
          <Route path="/heinzel" element={<Chat />} />
          <Route path="/meet" element={<Meet />} />
          <Route
            path="/list"
            element={
              <Beside>
                <Heinzelmaennchen />
              </Beside>
            }
          />
          <Route
            path="/heinzel/:id"
            element={
              <Beside>
                <HeinzelPage />
              </Beside>
            }
          />
        </Routes>
        <InsideHost beside={false} pageSeen chatSeen={false} />
      </div>
    </MemoryRouter>
  </Providers>,
);

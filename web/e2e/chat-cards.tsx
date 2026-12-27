// Mount the real chat with a Heinzel with production styles; `?mode=dark` turns dark mode on before the first paint. The
// page answers no API itself: the journey script fulfils every request, and `window.writes` streams an answer by hand.
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { DurableSession } from "../src/chat/DurableSession";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";

/** Where a link of the chat led, for the journey script: the page has a router of its own. */
function Where() {
  const { pathname, search } = useLocation();
  document.documentElement.dataset.where = pathname + search;
  return null;
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter initialEntries={["/heinzel"]}>
      <ThemeTokens />
      <Where />
      <div className="bg-background text-foreground">
        <Routes>
          <Route
            path="*"
            element={
              // Beside a page on a desk the chat is a pane, on a phone and an upright iPad it is the screen.
              <section aria-label="Chat" className="mx-auto flex h-dvh max-w-3xl flex-col lg:max-w-xl">
                <DurableSession sessionId={params.get("heinzel") ?? "missing"} onClose={() => {}} />
              </section>
            }
          />
        </Routes>
      </div>
    </MemoryRouter>
  </Providers>,
);

// Mount the real chat with a Heinzel with production styles; `?mode=dark` turns dark mode on before the first paint. The
// page answers no API itself: the journey script fulfils every request, and `window.writes` streams an answer by hand.
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { DurableSession } from "../src/chat/DurableSession";
import { InsideHost } from "../src/chat/inside/InsideHost";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import { steadyPress } from "../src/lib/steadyPress";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";
// As the app does (`main.tsx`), for the walk that presses while another card comes: `?steady`.
if (params.has("steady")) steadyPress();
/** hz has something new: the script of a walk says when the chat reads it. */
const client = queryClient();
Object.assign(window, { reread: () => client.invalidateQueries() });

/** Where a link of the chat led, for the journey script: the page has a router of its own. */
function Where() {
  const { pathname, search } = useLocation();
  document.documentElement.dataset.where = pathname + search;
  return null;
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={client}>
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
        {/* What the face beside an answer opens, as in the app: closed, it draws nothing. */}
        <InsideHost beside={false} pageSeen={false} chatSeen sheet />
      </div>
    </MemoryRouter>
  </Providers>,
);

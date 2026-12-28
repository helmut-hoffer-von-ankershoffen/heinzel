// Mount one Heinzel's chat with production styles; `?mode=dark` turns dark mode on before the first paint. The page
// answers no API itself: the journey script fulfils every request.
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { DurableSession } from "../src/chat/DurableSession";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter initialEntries={["/heinzel"]}>
      <ThemeTokens />
      <Routes>
        <Route
          path="/heinzel"
          element={
            // As in the workspace, whose panel stands around every chat.
            <div role="tabpanel" aria-label="Workspace">
              <section
                aria-label="Chat"
                className="mx-auto flex h-dvh max-w-3xl flex-col bg-background text-foreground sm:border-border sm:border-x"
              >
                <DurableSession sessionId={params.get("heinzel") ?? "missing"} onClose={() => {}} />
              </section>
            </div>
          }
        />
      </Routes>
    </MemoryRouter>
  </Providers>,
);

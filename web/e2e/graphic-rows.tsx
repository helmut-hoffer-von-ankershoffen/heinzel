// Mount the real Today widgets, the theme tokens and production styles in the Today grid; `?mode=dark` turns dark mode
// on before the first paint. The page answers no API itself: the journey script fulfils every request.
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { TodayWidgets } from "../src/components/Contributions";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const dark = new URLSearchParams(location.search).get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";
const asked: string[] = [];
(window as unknown as { asked: string[] }).asked = asked;
const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <ThemeTokens />
      <div className="min-h-screen bg-background text-foreground">
        <div className="mx-auto max-w-6xl">
          <section aria-label="Today" className="@container px-4 pt-3 pb-4 sm:px-6">
            <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))] gap-3">
              <TodayWidgets ask={{ name: "Helmi", ask: (text) => asked.push(text) }} />
            </ul>
          </section>
        </div>
      </div>
    </MemoryRouter>
  </Providers>,
);

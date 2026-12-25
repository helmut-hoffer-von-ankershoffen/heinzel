// Mount the real page of a Heinzel, or what waits on Today (`?view=today`), with production styles; `?mode=dark` turns
// dark mode on before the first paint. The page answers no API itself: the journey script fulfils every request.
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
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
    <section aria-label="Today" className="p-4">
      <h1 className="sr-only">Today</h1>
      <WaitingAsks shown={shown} />
    </section>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter
      initialEntries={[params.get("view") === "today" ? "/" : `/heinzel/${params.get("heinzel") ?? "missing"}`]}
    >
      <ThemeTokens />
      <div className="min-h-screen bg-background text-foreground">
        <Routes>
          <Route path="/" element={<Today />} />
          <Route path="/heinzel/:id" element={<HeinzelPage />} />
        </Routes>
      </div>
    </MemoryRouter>
  </Providers>,
);

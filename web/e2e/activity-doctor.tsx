// Mount the real Doctor page, the theme tokens and production styles; `?mode=dark` turns dark mode on before the first
// paint. The page answers no API itself: the journey script fulfils every request.
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import { Doctor } from "../src/pages/Doctor";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const dark = new URLSearchParams(location.search).get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";
const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <ThemeTokens />
      <div className="min-h-screen bg-background text-foreground">
        <Doctor />
      </div>
    </MemoryRouter>
  </Providers>,
);

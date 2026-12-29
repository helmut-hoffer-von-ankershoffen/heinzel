// Mount Settings > Places with production styles; `?mode=dark` turns dark mode on before the first paint, `?app=open`
// stands in for an app that may tell only while it is open. The journey script answers every request.
import { createRoot } from "react-dom/client";
import { Providers, queryClient } from "../src/app/providers";
import { PlacesPane } from "../src/place/Places";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";
let may = params.get("app");
if (may)
  Object.assign(window, {
    heinzelDesktop: {
      clientFlavor: "native",
      place: {
        id: "app-of-the-walk",
        now: async () => ({ word: "given" }),
        may: async () => may,
        always: async () => {
          may = "always";
          return may;
        },
        changed: async () => document.documentElement.setAttribute("data-told", "app"),
      },
    },
  });

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <div className="min-h-screen bg-background p-4 text-foreground">
      <div className="mx-auto max-w-2xl">
        <PlacesPane />
      </div>
    </div>
  </Providers>,
);

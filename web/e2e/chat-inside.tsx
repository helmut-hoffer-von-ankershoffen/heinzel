// Mount the whole app at the chat of a Heinzel (`?heinzel=`), so its bars and its side panel stand as a person sees
// them, with a page of Settings over it (`?settings=`), or at its large view (`?large`); `?mode=dark` turns dark mode on before the first paint. The journey script answers the API; what every page asks
// besides, and the script leaves open, comes from the tests' own fixtures.
import { createRoot } from "react-dom/client";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../src/App";
import { Providers, queryClient } from "../src/app/providers";
import { grabStrips } from "../src/lib/grabStrips";
import { focusPressedButtons } from "../src/lib/pressFocus";
import { doctor, noTeam, shell } from "../src/test/fixtures";
import "../src/index.css";

const known: Record<string, unknown> = {
  ...shell,
  "/api/system/doctor": doctor,
  "/api/team/show": noTeam,
  "/api/system/daemon/jobs": [],
};
const asked = globalThis.fetch.bind(globalThis);
globalThis.fetch = async (input, init) => {
  const response = await asked(input, init);
  const path = new URL(input instanceof Request ? input.url : String(input), location.href).pathname;
  return response.status === 404 && path in known ? Response.json(known[path]) : response;
};

grabStrips();
focusPressedButtons();
sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
const settings = params.has("settings") ? `&settings=${params.get("settings")}` : "";
const its = params.get("heinzel") ?? "";
const address = params.has("large") ? `/heinzel/${its}` : `/?chat=${its}${settings}`;
const router = createMemoryRouter(routes, { initialEntries: [address] });
createRoot(root).render(
  <Providers client={queryClient()}>
    <RouterProvider router={router} />
  </Providers>,
);

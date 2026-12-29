// Mount the whole app at one of its places (`?at=/notes?chat=…`), so the crew's screens stand as a person sees them;
// `?mode=dark` turns dark mode on before the first paint. The journey script answers the API; what every page asks
// besides, and the script leaves open, comes from the tests' own fixtures.
import { createRoot } from "react-dom/client";
import { createMemoryRouter, RouterProvider } from "react-router";
import { routes } from "../src/App";
import { Providers, queryClient } from "../src/app/providers";
import Crew from "../src/chat/inside/crew/Crew";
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
// `?part=page|beside`: only the tab "Crew" of "Look inside", as wide as the page or as the panel beside a chat. The frame
// shows that tab once hz answers what it asks; here it stands by itself.
const part = params.get("part");
const helmi = { sessionId: "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", name: "Helmi", newest: "", retired: false };
const alone = [
  {
    path: "*",
    element: (
      <main id="main" className="min-h-dvh bg-background text-foreground">
        {part === "beside" ? (
          <div className="h-dvh max-w-[340px] overflow-y-auto bg-card">
            <Crew {...helmi} size="beside" leave={(go) => go} toAll={() => undefined} />
          </div>
        ) : (
          <Crew {...helmi} size="page" leave={(go) => go} toAll={null} />
        )}
      </main>
    ),
  },
];
const router = createMemoryRouter(part ? alone : routes, { initialEntries: [params.get("at") ?? "/"] });
// Where the app is, for the journey: a memory router leaves the address alone.
const told = globalThis as unknown as { hzPlace: () => string };
told.hzPlace = () => `${router.state.location.pathname}${router.state.location.search}`;
createRoot(root).render(
  <Providers client={queryClient()}>
    <RouterProvider router={router} />
  </Providers>,
);

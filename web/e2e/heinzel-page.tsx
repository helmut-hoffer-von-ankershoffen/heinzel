// Mount the address of a Heinzel, "Inside NAME" large, with production styles; `?mode=dark` turns dark mode on before the first paint. The
// page answers no API itself: the journey script fulfils every request.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { InsideHost } from "../src/chat/inside/InsideHost";
import { HeinzelPage } from "../src/heinzel/HeinzelPage";
import { JobAsks } from "../src/heinzel/jobs/JobAsks";
import { Week } from "../src/heinzel/week/Week";
import { ThemeTokens } from "../src/layout/ThemeTokens";
import { OPEN_CHAT } from "../src/lib/chatIntent";
import { Heinzelmaennchen } from "../src/pages/Heinzelmaennchen";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";
window.addEventListener(OPEN_CHAT, () => document.documentElement.setAttribute("data-chat", "open"));

/** In place of the chat beside the page, once a press has opened it: the card that waits there, and nothing else. */
function Beside() {
  const id = new URLSearchParams(useLocation().search).get("chat");
  const [open, setOpen] = useState(false);
  useEffect(() => {
    const show = () => setOpen(true);
    window.addEventListener(OPEN_CHAT, show);
    return () => window.removeEventListener(OPEN_CHAT, show);
  }, []);
  if (!open || !id) return null;
  return (
    <aside aria-label="Chat">
      <JobAsks sessionId={id} name="Helmi" look={{}} />
    </aside>
  );
}

/** Where a press led, for the journey to read. */
const Address = () => <output hidden data-address={`${useLocation().pathname}${useLocation().search}`} />;

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter initialEntries={[params.get("at") ?? "/heinzel"]}>
      <ThemeTokens />
      <Address />
      <div className="min-h-screen bg-background text-foreground">
        <Routes>
          <Route path="/heinzel" element={<Heinzelmaennchen />} />
          <Route path="/heinzel/week" element={<Week />} />
          <Route path="/heinzel/:id" element={<HeinzelPage />} />
        </Routes>
        <Beside />
        <InsideHost beside={innerWidth >= 1000} pageSeen chatSeen={false} />
      </div>
    </MemoryRouter>
  </Providers>,
);

// Mount the real About dialog with production styles; the page opens it through the menu action, as the app does.
import { useEffect } from "react";
import { createRoot } from "react-dom/client";
import { AboutDialog } from "../src/about/AboutDialog";
import { requestMenuAction } from "../src/about/menu";
import { Providers, queryClient } from "../src/app/providers";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
/** Offers `openAbout` once the dialog listens: a child's effects run before its parent's, and `render` is async. */
function Ready() {
  useEffect(() => {
    Object.assign(window, { openAbout: () => requestMenuAction("about") });
  }, []);
  return null;
}
createRoot(root).render(
  <Providers client={queryClient()}>
    <AboutDialog />
    <Ready />
  </Providers>,
);

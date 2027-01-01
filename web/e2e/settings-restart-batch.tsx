import { useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { OperationDialog } from "../src/components/OperationDialog";
import { SettingsDialog } from "../src/layout/SettingsDialog";
import "../src/index.css";

/** The real Settings dialog; closing it leaves a button that opens it again, as the app's shell does. */
function Fixture() {
  const [open, setOpen] = useState(true);
  const [section, setSection] = useState<string | null>(null);
  return open ? (
    <SettingsDialog section={section} initialQuery="" onSection={setSection} onClose={() => setOpen(false)} />
  ) : (
    <button type="button" onClick={() => setOpen(true)}>
      Open settings
    </button>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <Fixture />
      <OperationDialog />
    </MemoryRouter>
  </Providers>,
);

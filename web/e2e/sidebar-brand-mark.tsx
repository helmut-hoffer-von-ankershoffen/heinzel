import { useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { Sidebar } from "../src/layout/Sidebar";
import "../src/index.css";

/** The real sidebar in a column of its own width; the sidebar's own button folds it to the rail and back. */
function Fixture() {
  const [collapsed, setCollapsed] = useState(false);
  return (
    <div className="flex h-dvh">
      <aside className={collapsed ? "w-14 bg-sidebar" : "w-64 bg-sidebar"}>
        <Sidebar
          collapsed={collapsed}
          onToggle={() => setCollapsed(!collapsed)}
          onSearch={() => {}}
          onNotifications={() => {}}
        />
      </aside>
    </div>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <Fixture />
    </MemoryRouter>
  </Providers>,
);

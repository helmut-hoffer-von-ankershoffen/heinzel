// The folders a Heinzel was given, mounted alone for the walk of chat-add.mjs: they stand on the Heinzel's page, which
// has a walk of its own.
import { createRoot } from "react-dom/client";
import { Providers, queryClient } from "@/app/providers";
import { GivenFolders } from "@/heinzel/folders/GivenFolders";

export function mount(sessionId: string, name: string) {
  const app = document.getElementById("root");
  if (app) app.hidden = true;
  const place = document.body.appendChild(document.createElement("main"));
  place.className = "mx-auto max-w-2xl p-4";
  createRoot(place).render(
    <Providers client={queryClient()}>
      <GivenFolders sessionId={sessionId} name={name} />
    </Providers>,
  );
}

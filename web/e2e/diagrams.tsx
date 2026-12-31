// Mount a real answer of a Heinzel, whose words the journey sets with `show(text, state)`; `?mode=dark` turns dark mode
// on before the first paint. `?as=note` shows them as a note does, `?as=report` as a report on a card.
import { useLayoutEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { Answer } from "../src/chat/answer/Answer";
import { Prose, type ProseState } from "../src/components/Prose";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const asked = new URLSearchParams(location.search);
const dark = asked.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";

function Page() {
  const [said, setSaid] = useState<{ text: string; state: ProseState; committed?: () => void }>({
    text: "",
    state: "whole",
  });
  (window as unknown as { show: (text: string, state?: ProseState) => Promise<void> }).show = (text, state = "whole") =>
    new Promise((committed) => setSaid({ text, state, committed }));
  useLayoutEffect(() => said.committed?.(), [said]);
  const as = asked.get("as");
  return (
    <div className="mx-auto max-w-3xl p-4 text-ui">
      <h1 className="text-lg font-semibold">Diagrams</h1>
      {as ? (
        <Prose small={as === "report"} state={said.state === "whole" ? "cut" : said.state}>
          {said.text}
        </Prose>
      ) : (
        <Answer sessionId="hz-01ARZ3NDEKTSV4RRFFQ69G5FAV" messageId="m1" text={said.text} state={said.state} />
      )}
    </div>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <div className="h-full overflow-y-auto bg-background text-foreground">
        <Page />
      </div>
    </MemoryRouter>
  </Providers>,
);

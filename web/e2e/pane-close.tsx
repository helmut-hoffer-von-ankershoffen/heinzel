import { AudioLines, Play } from "lucide-react";
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { FooterItem } from "../src/components/FooterItem";
import { PaneAction } from "../src/components/PaneActions";
import "../src/index.css";

/** A frame that is one big button and tells the page every press that reaches it, by name. */
const frame = (name: string) =>
  `<body style="margin:0"><button style="width:100%;height:100vh">${name} frame</button><script>
for (const type of ["touchstart", "pointerdown", "mousedown", "mouseup", "click"])
  addEventListener(type, () => parent.postMessage({ frame: "${name}", type }, "*"), true);
</script></body>`;

const pressed: string[] = [];
Object.assign(window, { pressed });
addEventListener("message", (event) => pressed.push(`${event.data.frame} ${event.data.type}`));

/** With `?long`, the pane is taller than a phone held sideways. */
const long = new URLSearchParams(location.search).has("long");

/** A header opener over a page with plain words, a button, a video frame, a dialog with a frame and room to scroll. */
function Page() {
  const [presses, setPresses] = useState(0);
  return (
    <div className="min-h-[200vh] bg-background text-foreground">
      <header className="flex h-14 items-center justify-end border-b border-border px-3">
        <FooterItem
          label="Audio visualizer"
          state="ok"
          icon={AudioLines}
          actions={
            <PaneAction icon={Play} onClick={() => {}}>
              Run action
            </PaneAction>
          }
        >
          <p className="p-2">Plain words in the pane.</p>
          <iframe title="In the pane" className="h-16 w-full" srcDoc={frame("pane")} />
          <div className={long ? "h-[40rem]" : "h-4"} />
        </FooterItem>
      </header>
      <div className="h-64" />
      <p className="p-3">Words beneath, not pressable.</p>
      <button
        type="button"
        className="m-3 h-11 rounded border border-border px-3"
        onClick={() => setPresses((n) => n + 1)}
      >
        Beneath {presses}
      </button>
      <iframe
        title="Video"
        className="m-3 h-40 w-[calc(100%-1.5rem)] border-4 border-border"
        srcDoc={frame("beneath")}
      />
      <dialog open className="fixed bottom-2 left-2 m-0 w-40 rounded border border-border bg-popover p-1">
        <iframe title="In a dialog" className="h-16 w-full" srcDoc={frame("dialog")} />
      </dialog>
    </div>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <BrowserRouter>
    <Page />
  </BrowserRouter>,
);

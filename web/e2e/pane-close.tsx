import { AudioLines, Play } from "lucide-react";
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { FooterItem } from "../src/components/FooterItem";
import { PaneAction } from "../src/components/PaneActions";
import "../src/index.css";

/** A header opener over a page with plain words, a button, a video frame and room to scroll. */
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
          <div className="h-24" />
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
        srcDoc="<body style='margin:0;background:#333;color:#fff;height:100vh'>Video frame</body>"
      />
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

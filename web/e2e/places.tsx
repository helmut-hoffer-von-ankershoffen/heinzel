// Mount Settings > Places with production styles; `?mode=dark` turns dark mode on before the first paint, `?app=open`
// stands in for an app that may tell only while it is open, `&plus=1` puts the field of a chat with its plus below. The
// journey script answers every request.
import { useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { Providers, queryClient } from "../src/app/providers";
import { ChatField } from "../src/chat/add/ChatField";
import { useThings } from "../src/chat/add/things";
import { PlacesPane } from "../src/place/Places";
import "../src/index.css";

sessionStorage.setItem("hz.token", "fixture-session");
const params = new URLSearchParams(location.search);
const dark = params.get("mode") === "dark";
document.documentElement.classList.toggle("dark", dark);
document.documentElement.style.colorScheme = dark ? "dark" : "light";
let may = params.get("app");
if (may)
  Object.assign(window, {
    heinzelDesktop: {
      clientFlavor: "native",
      place: {
        id: "app-of-the-walk",
        now: async (ask: boolean) =>
          ask
            ? {
                word: "given",
                place: { latitude: 38.7223, longitude: -9.1393, accuracy: 20, at: new Date().toISOString() },
              }
            : null, // not asked yet
        may: async () => may,
        always: async () => {
          may = "always";
          return may;
        },
        changed: async () => document.documentElement.setAttribute("data-told", "app"),
      },
    },
  });

/** The field of a chat, in a form as there: Enter in the plus must not send it. */
function Chat() {
  const things = useThings("hz-of-the-walk");
  const input = useRef<HTMLTextAreaElement>(null);
  const [text, setText] = useState("");
  return (
    <form
      className="fixed inset-x-0 bottom-0 mx-auto max-w-3xl bg-background p-3"
      onSubmit={(event) => {
        event.preventDefault();
        document.documentElement.setAttribute("data-sent", "");
      }}
    >
      <ChatField
        {...{ sessionId: "hz-of-the-walk", name: "Pip", things, input, id: "field", label: "Message Pip", value: text }}
        {...{ maxLength: 4000, placeholder: "Message Pip", disabled: false, onValue: setText, onKeyDown: () => {} }}
        signs={[]}
        onSigns={() => {}}
        send={{ label: "Send", disabled: !text }}
        stop={undefined}
      />
    </form>
  );
}

const root = document.getElementById("root");
if (!root) throw new Error("Missing fixture root");
createRoot(root).render(
  <Providers client={queryClient()}>
    <MemoryRouter>
      <div className="min-h-screen bg-background p-4 text-foreground">
        <div className="mx-auto max-w-2xl">
          <PlacesPane />
        </div>
        {params.has("plus") && <Chat />}
      </div>
    </MemoryRouter>
  </Providers>,
);

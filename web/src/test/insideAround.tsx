// The shell in small for a test of a chat or of a Heinzel's page: the routes, and the one "Inside NAME" of the app.
import { Outlet } from "react-router";
import { InsideHost } from "@/chat/inside/InsideHost";
import { ChatPlaceContext } from "@/chat/inside/place";
import { useSlot } from "@/chat/inside/slots";

export function InsideAround({ chatSeen = false }: Readonly<{ chatSeen?: boolean }>) {
  const large = useSlot("page")?.sessionId ?? null;
  return (
    <ChatPlaceContext value={{ panel: "right", width: 360, large }}>
      <Outlet />
      <InsideHost beside pageSeen chatSeen={chatSeen} />
    </ChatPlaceContext>
  );
}

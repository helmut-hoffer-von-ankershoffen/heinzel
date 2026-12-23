// The iPhone and iPad app opens the workspace used last by itself. Its list stays one tap away here, for whoever has more
// than one; with one there is nothing to choose.
import { Network } from "lucide-react";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { nativeMobileWorkspace, nativeWorkspaces } from "./titlebar";

/** Whether the app knows another workspace, asked again when the window comes back. */
function useSeveral(): boolean {
  const [several, setSeveral] = useState(false);
  useEffect(() => {
    const workspaces = nativeMobileWorkspace() ? nativeWorkspaces() : undefined;
    if (!workspaces?.several) return;
    let shown = true;
    const ask = () =>
      void workspaces.several?.().then(
        (more) => shown && setSeveral(more === true),
        () => undefined,
      );
    ask();
    window.addEventListener("focus", ask);
    return () => {
      shown = false;
      window.removeEventListener("focus", ask);
    };
  }, []);
  return several;
}

export function WorkspacesButton() {
  const several = useSeveral();
  if (!several) return null;
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-haspopup="dialog"
      aria-label={t("top.workspaces")}
      title={t("top.workspaces")}
      className="size-11 rounded-full"
      onClick={() =>
        void nativeWorkspaces()
          ?.open()
          .catch(() => undefined)
      }
    >
      <Network aria-hidden />
    </Button>
  );
}

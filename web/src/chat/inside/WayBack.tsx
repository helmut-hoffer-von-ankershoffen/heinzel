// In compact layouts the menu takes this slot and the page shortcut moves to the footer.
import { ChevronLeft } from "lucide-react";
import { useContext } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { ChatPlaceContext } from "./place";

export function WayBack() {
  const { back, navigation } = useContext(ChatPlaceContext);
  if (navigation) return navigation;
  if (!back) return null;
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      data-pane-action
      onClick={back}
      aria-label={t("head.back")}
      title={t("head.back")}
    >
      <ChevronLeft aria-hidden className="size-5" />
    </Button>
  );
}

/** The head of a chat that isn't there yet: only where nothing else leads back. */
export function BareHead() {
  const { back } = useContext(ChatPlaceContext);
  if (!back) return null;
  return (
    <div className="chat-panel-header flex shrink-0 items-center border-b border-border px-2">
      <WayBack />
    </div>
  );
}

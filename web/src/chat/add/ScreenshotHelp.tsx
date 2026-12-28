// macOS lets the app see no screen yet: a window can be chosen all the same, and one line says how to allow areas.
import { AppWindow } from "lucide-react";
import type { RefObject } from "react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { Sheet } from "./Sheet";

export default function ScreenshotHelp({
  opener,
  onWindow,
  onClose,
}: {
  opener: RefObject<HTMLElement | null>;
  onWindow: () => void;
  onClose: () => void;
}) {
  return (
    <Sheet title={t("add.shot")} opener={opener} onClose={onClose}>
      <p className="px-1">{t("add.shot.allow")}</p>
      <PaneActions align="end" words="all">
        <PaneAction icon={AppWindow} primary onClick={onWindow}>
          {t("add.shot.window")}
        </PaneAction>
      </PaneActions>
    </Sheet>
  );
}

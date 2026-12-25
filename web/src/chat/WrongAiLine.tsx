// Above the composer, before anybody types: this hz uses an AI that Heinzels can't work through, and one press to where
// that is changed. Where every message would fail, the person hears it first and not from the first failed one.
import { Settings } from "lucide-react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import type { WrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";

export function WrongAiLine({ wrong, settings, page }: { wrong: WrongAi; settings: string; page: string }) {
  return (
    <div className="rounded-lg border border-warn bg-card p-3 text-sm">
      <p role="status">{wrong.says}</p>
      <PaneActions>
        <PaneAction icon={Settings} to={wrong.own ? page : settings}>
          {t("wrongAi.choose")}
        </PaneAction>
      </PaneActions>
    </div>
  );
}

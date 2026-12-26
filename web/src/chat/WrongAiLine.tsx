// Above the composer, before anybody types, and above its jobs, which wait: this hz uses an AI that Heinzels can't work
// through or that nobody signed in to, or the Heinzel has cost what it may, and one press to where that is changed. Where
// every message would fail, the person hears it first and not from the first failed one.
import { Settings } from "lucide-react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { limitSetting, type WrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";

export function WrongAiLine({
  wrong,
  settings,
  page = null,
}: {
  wrong: WrongAi;
  settings: string;
  /** The Heinzel's page, where its own AI is chosen; none on that page itself, where the choice stands below. */
  page?: string | null;
}) {
  const to = wrong.limit ? limitSetting(wrong.limit) : wrong.own ? page : settings;
  return (
    <div className="rounded-lg border border-warn bg-card p-3 text-sm">
      <p role="status">{wrong.says}</p>
      {to && (
        <PaneActions>
          <PaneAction icon={Settings} to={to}>
            {t(wrong.limit ? "chat.limit.change" : wrong.own ? "wrongAi.choose" : "wrongAi.settings")}
          </PaneAction>
        </PaneActions>
      )}
    </div>
  );
}

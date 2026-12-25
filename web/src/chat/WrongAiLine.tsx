// Above the composer, before anybody types: this hz uses an AI that Heinzels can't work through, and one press to where
// that is changed. Where every message would fail, the person hears it first and not from the first failed one.
import { Settings } from "lucide-react";
import { Link } from "react-router";
import { Button } from "@/components/ui/button";
import type { WrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";

export function WrongAiLine({ wrong, settings, page }: { wrong: WrongAi; settings: string; page: string }) {
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-warn bg-card p-3 text-sm">
      <p role="status">{wrong.says}</p>
      <Button asChild data-pane-action className="self-start">
        <Link to={wrong.own ? page : settings}>
          <Settings aria-hidden />
          {t("wrongAi.choose")}
        </Link>
      </Button>
    </div>
  );
}

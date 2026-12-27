// In the connectors behind the plus: the way to the key of the search service while it has none, and to the search of
// Settings for whatever is not on this list, such as a plugin.
import { KeyRound, Search } from "lucide-react";
import { useNavigate } from "react-router";
import { useWebSearchStanding } from "@/api/queries";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { WEB_SEARCH } from "@/layout/connectorSearch";

/** `words`: what was looked for here; `none`: and not found. */
export function SearchKeyLine({
  words,
  none,
  className,
  onLeave,
}: {
  words: string;
  none: boolean;
  className: string;
  onLeave: () => void;
}) {
  const navigate = useNavigate();
  const [key, search] = [useSettingsTarget(WEB_SEARCH), useSettingsTarget("")];
  const now = useWebSearchStanding().data;
  const go = (to: string) => () => {
    onLeave();
    void navigate(to);
  };
  return (
    <>
      {now?.service && now.key === "missing" && (
        <Button type="button" variant="ghost" className={className} onClick={go(key)}>
          <KeyRound aria-hidden />
          {t("add.con.key", { service: now.service })}
        </Button>
      )}
      {none && (
        <Button
          type="button"
          variant="ghost"
          className={className}
          onClick={go(search.replace("settings=", `settings=&q=${encodeURIComponent(words.trim())}`))}
        >
          <Search aria-hidden />
          {t("add.con.look")}
        </Button>
      )}
    </>
  );
}

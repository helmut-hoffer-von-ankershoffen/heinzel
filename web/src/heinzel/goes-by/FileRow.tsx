// One instruction file in the list: what it is called, how large it is, who changed it last and whether the last answer
// had it; below that whether this Heinzel goes by it, or the question a changed one waits with.
import { ChevronRight, FileText as Sheet } from "lucide-react";
import { useId } from "react";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { Switch } from "@/components/ui/switch";
import { t } from "@/i18n";
import { changedWords, type Press, type Row, sizeWords, standsWords, whoChanged, whyWords } from "./list";

/** By which its row is found again. */
export const refOf = ({ folder, path }: Pick<Row, "folder" | "path">): string => `${folder}/${path}`;

type Props = {
  row: Row;
  name: string;
  zone: string | undefined;
  busy: boolean;
  onRead: (changes: boolean) => void;
  onPress: (press: Press) => void;
};

export function FileRow({ row, name, zone, busy, onRead, onPress }: Readonly<Props>) {
  const id = useId();
  const { folder, path } = row;
  if (row.state === "not-taken")
    return (
      <li className="flex min-h-11 items-start gap-3 px-3 py-2">
        <Sheet aria-hidden className="mt-0.5 size-4 shrink-0 text-icon" />
        <span className="min-w-0 flex-1">
          <span className="block [overflow-wrap:anywhere]">{path}</span>
          <span className="block text-muted-foreground text-xs [overflow-wrap:anywhere]">{whyWords(row)}</span>
        </span>
      </li>
    );
  const says = [sizeWords(row.letters), changedWords(row, zone), standsWords(row)].filter(Boolean).join(" · ");
  return (
    <li className="flex flex-col px-3 py-1">
      <NavRow data-ref={refOf(row)} onClick={() => onRead(false)} className="-mx-2 py-1.5">
        <Sheet aria-hidden className="ml-2 size-4 shrink-0 text-icon" />
        <span className="min-w-0 flex-1">
          <span id={`${id}file`} className="block [overflow-wrap:anywhere]">
            {path}
          </span>
          <span className="block text-muted-foreground text-xs [overflow-wrap:anywhere]">{says}</span>
        </span>
        <ChevronRight aria-hidden className="mr-2 size-4 shrink-0 text-icon" />
      </NavRow>
      {row.state === "waits" && (
        <div className="mb-1 ml-7 flex flex-col gap-2 rounded-lg bg-muted px-3 py-2">
          <p className="[overflow-wrap:anywhere]">
            {row.by === "heinzel"
              ? t("goesBy.asks", { who: whoChanged(row), file: path })
              : t("goesBy.asksOutside", { file: path })}
            {row.goes_on && ` ${t("goesBy.goesOn", { name })}`}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="outline"
              className="min-h-11"
              aria-describedby={`${id}file`}
              onClick={() => onRead(row.goes_on)}
            >
              {t(row.goes_on ? "goesBy.see" : "goesBy.read")}
            </Button>
            <Button
              type="button"
              className="min-h-11"
              disabled={busy}
              aria-label={t("goesBy.yesName", { file: path })}
              onClick={() => onPress({ do: "yes", folder, path, digest: row.digest })}
            >
              {t("goesBy.yes")}
            </Button>
          </div>
        </div>
      )}
      <div className="ml-7 flex min-h-11 items-center gap-3">
        <span id={`${id}goes`} className="min-w-0 flex-1 text-muted-foreground text-xs">
          {t("goesBy.switch", { name })}
        </span>
        <Switch
          labelledBy={`${id}file ${id}goes`}
          on={row.state !== "off"}
          disabled={busy}
          onToggle={() => onPress({ do: "switch", folder, path, on: row.state === "off" })}
        />
      </div>
    </li>
  );
}

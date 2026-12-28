// The connectors of the person's Claude account, above the list: one press switches on all that work there, or one line
// says what keeps hz from them. It stands behind the plus of a chat and in Settings; without an account it is not there.
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { type ToolPlaces, useChangePlaces } from "./places";

export function AccountLine({ account }: Readonly<{ account: ToolPlaces["account"] | undefined }>) {
  const change = useChangePlaces();
  if (!account) return null;
  const { asking, could, says } = account;
  const line = change.isError ? change.error.message || t("places.failed") : asking ? t("places.asking") : says;
  if (!line && !could) return null;
  return (
    <div data-account-line="" className="flex min-w-0 flex-col items-start gap-1.5 px-2 pb-1.5">
      {could > 0 && (
        <Button
          type="button"
          variant="outline"
          className="h-auto min-h-9 max-w-full whitespace-normal py-1.5 text-left pointer-coarse:min-h-11"
          disabled={change.isPending}
          onClick={() => change.mutate({ does: "use-account" })}
        >
          {t(could === 1 ? "places.useOne" : "places.useAll", { count: could })}
        </Button>
      )}
      {line && (
        <p role={change.isError ? "alert" : "status"} className="text-muted-foreground text-xs">
          {line}
        </p>
      )}
    </div>
  );
}

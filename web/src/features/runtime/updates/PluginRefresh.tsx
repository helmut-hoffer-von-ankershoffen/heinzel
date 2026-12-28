// Updating one plugin that is installed from a git checkout or a folder on this computer, on the person's request:
// automatic updates never touch it. The server says first whether that can work; when it can't, the line says why and
// what to do, and there is no button.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, type SchemaPluginRefresh, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { stream } from "@/api/stream";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";

export function PluginRefresh({ name }: Readonly<{ name: string }>) {
  const client = useQueryClient();
  const query = (preview: boolean) =>
    unwrap(api.POST("/system/plugin/refresh", { params: { query: { distribution: name, preview } } }));
  const check = useQuery({ queryKey: keys.web.pluginRefresh(name), queryFn: () => query(true), retry: false });
  const update = useMutation({
    // Installing again can take minutes: the operation stream keeps the request alive (as Add and Remove do).
    mutationFn: () =>
      stream<SchemaPluginRefresh>("/system/plugin/refresh", { distribution: name, preview: false }, () => {}),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.web.pluginRefresh(name) }),
  });
  if (update.isSuccess)
    return (
      <p role="status" className="mt-1 text-xs break-words">
        {update.data.state === "current" ? t("updates.refreshCurrent", { name }) : update.data.message}
      </p>
    );
  const state = check.data;
  // A look that failed changed nothing: said quietly, with a way to look again.
  if (!state && check.isError)
    return (
      <div data-row-actions="" className="mt-1 text-xs break-words text-muted-foreground">
        <p>{t("updates.refreshUnknown", { name })}</p>
        {check.error instanceof ApiError && <p>{check.error.message}</p>}
        <Button
          variant="outline"
          size="sm"
          className="mt-1 min-h-[44px] min-w-[44px]"
          aria-label={t("updates.lookAgainFor", { name })}
          onClick={() => void check.refetch()}
        >
          {t("updates.lookAgain")}
        </Button>
      </div>
    );
  if (!state)
    return <p className="mt-1 text-xs text-muted-foreground">{t("updates.refreshChecking", { name })}</p>;
  if (state.state === "blocked")
    return (
      <div data-row-actions="" className="mt-1 text-xs break-words">
        <p>{state.reason}</p>
        {state.fix && <p className="text-muted-foreground">{state.fix}</p>}
      </div>
    );
  return (
    <div data-row-actions="" className="mt-1">
      <Button
        variant="outline"
        size="sm"
        className="h-auto min-h-[44px] min-w-[44px] text-left whitespace-normal"
        disabled={update.isPending}
        onClick={() => update.mutate()}
      >
        {t("updates.refresh", { name })}
      </Button>
      {update.isError && (
        <p role="alert" className="text-xs break-words text-bad">
          {t("updates.refreshFailed", { name, reason: update.error.message })}
        </p>
      )}
    </div>
  );
}

// A plugin whose repository can't be read stops an update until the person chooses: keep the installed version (hz and
// the other plugins update, automatic updates too) or leave things as they are. The same choice can be undone here.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";

export function PluginKeep({
  name,
  undo,
  onChanged,
}: Readonly<{ name: string; undo: boolean; onChanged?: () => void }>) {
  const client = useQueryClient();
  const choose = useMutation({
    mutationFn: () => unwrap(api.POST("/system/keep", { params: { query: { plugin: name, undo } } })),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: keys.web.autoUpdate });
      onChanged?.();
    },
  });
  return (
    <div className="mt-1">
      {choose.isSuccess ? (
        <p role="status" className="text-xs break-words">
          {choose.data.message}
        </p>
      ) : (
        <Button
          variant={undo ? "ghost" : "outline"}
          size="sm"
          className="h-auto min-h-[44px] min-w-[44px] text-left whitespace-normal"
          disabled={choose.isPending}
          onClick={() => choose.mutate()}
        >
          {t(undo ? "updates.keepUndo" : "updates.keep", { name })}
        </Button>
      )}
      {choose.isError && (
        <p role="alert" className="text-xs break-words text-bad">
          {choose.error instanceof ApiError ? choose.error.message : t("updates.keepFailed")}
        </p>
      )}
    </div>
  );
}

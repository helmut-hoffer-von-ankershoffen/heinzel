// The address of a Heinzel that isn't in this workspace: where it lives and the way there, or that nobody has it.
import { NeighbourRow } from "@/heinzel/NeighbourRow";
import { t } from "@/i18n";
import { useNeighbours } from "@/workspaces/workspaces";

export function NotHere({ sessionId }: { sessionId: string }) {
  const one = useNeighbours().data?.find(({ id }) => id === sessionId);
  return (
    <div className="mx-auto w-full max-w-3xl p-4 sm:p-6">
      {one ? (
        <ul className="rounded-xl border border-border bg-card">
          <NeighbourRow one={one} face="size-10" />
        </ul>
      ) : (
        <p role="alert">{t("page.loadError")}</p>
      )}
    </div>
  );
}

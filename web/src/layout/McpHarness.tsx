// Settings, MCP, Coding tools (ADR 0171): Heinzelmännchen in Claude Code, Codex and Cursor at user level. An add is
// written only after the dialog showed the exact file and server entry; removal takes only the entry hz wrote.
import { Plus, Trash2, X } from "lucide-react";
import { useRef } from "react";
import { createPortal } from "react-dom";
import {
  type HarnessChange,
  type HarnessClient,
  type HarnessState,
  useHarnessChange,
  useHarnesses,
  useHarnessPlan,
} from "@/api/mcp";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { useOverlayTarget } from "@/lib/overlayTarget";
import { usePaneFocus } from "@/lib/paneFocus";

const NAMES: Record<HarnessClient, string> = { claude: "Claude Code", codex: "Codex", cursor: "Cursor" };

function AddDialog({
  change,
  busy,
  onCancel,
  onAdd,
}: Readonly<{ change: HarnessChange; busy: boolean; onCancel: () => void; onAdd: () => void }>) {
  const overlayTarget = useOverlayTarget();
  const box = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: true, pane: box, onClose: onCancel });
  const name = NAMES[change.client];
  const what =
    change.action === "create" ? "mcp.addCreates" : change.action === "add" ? "mcp.addKeeps" : "mcp.addNothing";
  return createPortal(
    <div
      ref={box}
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="harness-add-title"
      className="confirmation-dialog fixed z-(--layer-modal) max-h-[calc(var(--hz-viewport-height,100dvh)-2rem)] w-[min(32rem,calc(var(--hz-viewport-width,100vw)-2rem))] overflow-y-auto rounded-xl border border-border bg-popover p-4 text-sm shadow-xl"
    >
      <p id="harness-add-title" className="font-medium">
        {t("mcp.addTitle", { client: name })}
      </p>
      <p className="mt-1 text-muted-foreground">{t(what)}</p>
      <code className="mt-2 block break-all">{change.path}</code>
      <code className="mt-2 block break-all rounded-md bg-muted p-2 text-xs">
        {change.server}: {[change.entry.command, ...change.entry.args].join(" ")}
      </code>
      <PaneActions align="end" words="all">
        <PaneAction key="cancel" icon={X} autoFocus onClick={onCancel}>
          {t("mcp.cancel")}
        </PaneAction>
        <PaneAction key="add" icon={Plus} primary disabled={busy} onClick={onAdd}>
          {t("mcp.addConfirm")}
        </PaneAction>
      </PaneActions>
    </div>,
    overlayTarget(),
  );
}

function HarnessRow({
  state,
  onAdd,
  onRemove,
  busy,
}: Readonly<{ state: HarnessState; onAdd: () => void; onRemove: () => void; busy: boolean }>) {
  const name = NAMES[state.client];
  return (
    <li className="flex items-center justify-between gap-3 py-2">
      <div className="min-w-0">
        <p>{name}</p>
        <p className="text-muted-foreground">{state.error ?? t(`mcp.${state.configuration ?? "missing"}`)}</p>
      </div>
      {state.configuration === "missing" && (
        <PaneAction icon={Plus} disabled={busy} onClick={onAdd}>
          {t("mcp.add", { client: name })}
        </PaneAction>
      )}
      {state.configuration === "matching" && (
        <PaneAction icon={Trash2} disabled={busy} onClick={onRemove}>
          {t("mcp.remove", { client: name })}
        </PaneAction>
      )}
    </li>
  );
}

export function McpHarness() {
  const harnesses = useHarnesses();
  const plan = useHarnessPlan();
  const install = useHarnessChange("install");
  const uninstall = useHarnessChange("uninstall");
  const clients = harnesses.data?.clients;
  if (!clients) return null;
  const busy = plan.isPending || install.isPending || uninstall.isPending;
  const error = plan.error ?? install.error ?? uninstall.error;
  return (
    <section aria-labelledby="mcp-tools" className="space-y-2">
      <h4 id="mcp-tools" className="font-medium">
        {t("mcp.tools")}
      </h4>
      <p className="text-muted-foreground">{t("mcp.toolsHint")}</p>
      <ul className="divide-y divide-border">
        {clients.map((state) => (
          <HarnessRow
            key={state.client}
            state={state}
            busy={busy}
            onAdd={() => {
              install.reset();
              uninstall.reset();
              plan.mutate(state.client);
            }}
            onRemove={() => {
              plan.reset();
              uninstall.mutate({ client: state.client });
            }}
          />
        ))}
      </ul>
      {error && (
        <p role="alert" className="text-warn">
          {error.message}
        </p>
      )}
      {plan.data && (
        <AddDialog
          change={plan.data}
          busy={install.isPending}
          onCancel={() => plan.reset()}
          onAdd={() => {
            const change = plan.data;
            install.mutate({ client: change.client, confirm: change.confirm }, { onSettled: () => plan.reset() });
          }}
        />
      )}
    </section>
  );
}

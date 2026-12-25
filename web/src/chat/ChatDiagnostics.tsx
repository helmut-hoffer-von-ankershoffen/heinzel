import { ArrowLeft, X } from "lucide-react";
import { type ReactNode, type RefObject, useLayoutEffect, useRef, useState } from "react";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { usePaneFocus } from "@/lib/paneFocus";

type Tool = { name: string; description: string };
type Server = {
  name: string;
  internal: boolean;
  offered: boolean;
  tools: Tool[];
  tool_count: number | null;
  scope?: string | null;
  running?: boolean | null;
  cached_tool_count?: number | null;
  gateway_tool_count?: number;
  gateway_tools?: Tool[];
};
export type Diagnostics = {
  preparation_ms: number;
  discovery_ms: number;
  provider_ms: number;
  internal_tool_ms?: number;
  mcp_discovery_ms?: number;
  mcp_tool_ms?: number;
  requests: number;
  context: {
    messages?: number;
    input_tokens?: number | null;
    window_tokens?: number | null;
    instruction_chars?: number | null;
    user_parts?: number;
    system_parts?: number;
    tool_results?: number;
    responses?: number;
  };
  servers: Server[];
};

const nonnegative = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value) && value >= 0;

function validTool(value: unknown): boolean {
  if (!value || typeof value !== "object") return false;
  const tool = value as Tool;
  return (
    typeof tool.name === "string" &&
    tool.name.length <= 128 &&
    typeof tool.description === "string" &&
    tool.description.length <= 512
  );
}

function validGateway(server: Server): boolean {
  if (server.gateway_tool_count === undefined) return server.gateway_tools === undefined;
  return (
    !server.internal &&
    Number.isInteger(server.gateway_tool_count) &&
    nonnegative(server.gateway_tool_count) &&
    Array.isArray(server.gateway_tools) &&
    server.gateway_tools.length <= 100 &&
    server.gateway_tools.length <= server.gateway_tool_count &&
    server.gateway_tools.every(validTool)
  );
}

function validServer(value: unknown): boolean {
  if (!value || typeof value !== "object") return false;
  const server = value as Server;
  if (
    typeof server.name !== "string" ||
    server.name.length > 128 ||
    typeof server.internal !== "boolean" ||
    typeof server.offered !== "boolean" ||
    !Array.isArray(server.tools) ||
    server.tools.length > 2048
  )
    return false;
  if (server.scope != null && !["user", "project", "plugin"].includes(server.scope)) return false;
  if (server.running != null && typeof server.running !== "boolean") return false;
  if (server.cached_tool_count != null && !nonnegative(server.cached_tool_count)) return false;
  if (!validGateway(server)) return false;
  const countValid = server.offered
    ? nonnegative(server.tool_count) && server.tool_count >= server.tools.length
    : server.tool_count === null && server.tools.length === 0;
  return countValid && server.tools.every(validTool);
}

/** Treat the stream as data, not markup, and ignore malformed or oversized snapshots. */
export function diagnosticsEvent(value: Record<string, unknown>): Diagnostics | null {
  if (
    ![value.preparation_ms, value.discovery_ms, value.provider_ms, value.requests].every(nonnegative) ||
    !value.context ||
    typeof value.context !== "object" ||
    !Array.isArray(value.servers) ||
    value.servers.length > 512 ||
    !value.servers.every(validServer)
  )
    return null;
  const context = value.context as Diagnostics["context"];
  const optionalCounts = [
    value.internal_tool_ms,
    value.mcp_discovery_ms,
    value.mcp_tool_ms,
    context.messages,
    context.input_tokens,
    context.window_tokens,
    context.instruction_chars,
    context.user_parts,
    context.system_parts,
    context.tool_results,
    context.responses,
  ];
  if (optionalCounts.some((value) => value != null && !nonnegative(value))) return null;
  return value as Diagnostics;
}

const duration = (ms: number) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(2)} s`);

/** It fills the chat from under the head, which is lower on a phone, to the message box, which grows as one writes. */
function useBetweenHeadAndMessageBox(pane: RefObject<HTMLElement | null>) {
  useLayoutEffect(() => {
    const element = pane.current;
    const chat = element?.parentElement;
    const head = element?.previousElementSibling;
    const lower = chat?.lastElementChild;
    if (!element || !chat || !head || !lower || lower === element) return;
    const place = () => {
      const box = chat.getBoundingClientRect();
      element.style.top = `${head.getBoundingClientRect().bottom - box.top}px`;
      element.style.bottom = `${box.bottom - lower.getBoundingClientRect().top}px`;
    };
    place();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(place);
    for (const part of [chat, head, lower]) observer.observe(part);
    return () => observer.disconnect();
  }, [pane]);
}

export function ChatDiagnostics({
  turns,
  onClose,
}: Readonly<{
  turns: { id: string; snapshot: Diagnostics }[];
  onClose: () => void;
}>) {
  const [selected, setSelected] = useState<string | null>(null);
  const [turnId, setTurnId] = useState<string | null>(null);
  const snapshot = turns.find((turn) => turn.id === turnId)?.snapshot ?? turns.at(-1)?.snapshot ?? null;
  const server = snapshot?.servers.find((item) => `${item.internal}:${item.name}` === selected);
  const pane = useRef<HTMLElement>(null);
  usePaneFocus({ open: true, pane, onClose });
  useBetweenHeadAndMessageBox(pane);
  let content: ReactNode;
  if (!snapshot) content = <p>Send a message to measure a turn. Earlier turns are not available.</p>;
  else if (server) content = <ServerDetails server={server} measured={snapshot.context.messages != null} />;
  else content = <SnapshotOverview snapshot={snapshot} onSelect={setSelected} />;

  return (
    <aside
      ref={pane}
      aria-label="Chat diagnostics"
      className="absolute right-0 z-20 flex w-full max-w-80 flex-col border-l border-border bg-background shadow-xl"
    >
      <div className="flex items-center justify-between border-b border-border p-3">
        <h3 className="font-medium">{server ? server.name : "Chat diagnostics"}</h3>
        <PaneAction ghost icon={server ? ArrowLeft : X} onClick={server ? () => setSelected(null) : onClose}>
          {server ? "Back to chat diagnostics" : "Close chat diagnostics"}
        </PaneAction>
      </div>
      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3 text-sm">
        {turns.length > 0 && (
          <label className="flex items-center gap-2">
            <span>Turn</span>
            <select
              className="min-h-11 rounded border border-border bg-input px-2"
              value={turnId ?? turns.at(-1)?.id}
              onChange={(event) => {
                setTurnId(event.target.value);
                setSelected(null);
              }}
            >
              {turns.map((turn, index) => (
                <option key={turn.id} value={turn.id}>
                  Turn {index + 1}
                </option>
              ))}
            </select>
          </label>
        )}
        {content}
      </div>
    </aside>
  );
}

function offeredStatus(server: Server, measured: boolean): string {
  if (server.offered) return `Offered · ${server.tool_count} tools`;
  if (!measured) return "Not measured yet";
  return "No tools directly offered to the provider in this request.";
}

function connectionStatus(running: boolean | null | undefined): string {
  if (running == null) return "Connection status unavailable";
  return running ? "Running when sampled" : "Not running when sampled";
}

function ServerDetails({ server, measured }: Readonly<{ server: Server; measured: boolean }>) {
  return (
    <section>
      <p>{offeredStatus(server, measured)}</p>
      <p className="text-muted-foreground">
        {server.internal ? "Heinzel operations" : `${server.scope ?? "External"} MCP server`}
        {!server.internal && ` · ${connectionStatus(server.running)}`}
      </p>
      <ul className="mt-3 space-y-3">
        {server.tools.map((tool) => (
          <li key={tool.name}>
            <strong className="break-all">{tool.name}</strong>
            {tool.description && <p className="break-words text-muted-foreground">{tool.description}</p>}
          </li>
        ))}
      </ul>
      {server.cached_tool_count != null && <p>Cached descriptors when sampled: {server.cached_tool_count}</p>}
      {!server.internal && server.gateway_tool_count === undefined && (
        <p>Gateway tool count: not measured in this turn.</p>
      )}
      {server.gateway_tool_count !== undefined && (
        <section>
          <p>Gateway tools at last discovery: {server.gateway_tool_count}</p>
          <p className="text-muted-foreground">
            Accessed through the gateway; not directly offered to the provider. Availability is checked again on use.
          </p>
          <ul className="mt-3 space-y-3">
            {server.gateway_tools?.map((tool) => (
              <li key={tool.name}>
                <strong className="break-all">{tool.name}</strong>
                {tool.description && <p className="break-words text-muted-foreground">{tool.description}</p>}
              </li>
            ))}
          </ul>
          {server.gateway_tool_count > (server.gateway_tools?.length ?? 0) && (
            <p>Showing the first {server.gateway_tools?.length ?? 0} gateway tools.</p>
          )}
        </section>
      )}
      {server.tool_count != null && server.tool_count > server.tools.length && (
        <p>Showing the first {server.tools.length} tools.</p>
      )}
    </section>
  );
}

function SnapshotOverview({
  snapshot,
  onSelect,
}: Readonly<{ snapshot: Diagnostics; onSelect: (key: string) => void }>) {
  return (
    <div className="space-y-4">
      <TimingDetails snapshot={snapshot} />
      <ContextDetails snapshot={snapshot} />
      <ServerList snapshot={snapshot} onSelect={onSelect} />
    </div>
  );
}

function TimingDetails({ snapshot }: Readonly<{ snapshot: Diagnostics }>) {
  return (
    <section className="space-y-1">
      <h4 className="font-medium">Timings</h4>
      <p>Preparation: {duration(snapshot.preparation_ms)}</p>
      <p>Tool preparation: {duration(snapshot.discovery_ms)}</p>
      <p>
        Internal tool calls: {snapshot.internal_tool_ms == null ? "Not measured" : duration(snapshot.internal_tool_ms)}
      </p>
      <p>MCP discovery: {snapshot.mcp_discovery_ms == null ? "Not measured" : duration(snapshot.mcp_discovery_ms)}</p>
      <p>MCP tool calls: {snapshot.mcp_tool_ms == null ? "Not measured" : duration(snapshot.mcp_tool_ms)}</p>
      <p className="text-xs text-muted-foreground">
        Tool totals include failures and may overlap when calls run together.
      </p>
      <p>
        Provider requests: {snapshot.requests ? duration(snapshot.provider_ms) : "Not measured yet"} (
        {snapshot.requests})
      </p>
    </section>
  );
}

function ContextDetails({ snapshot }: Readonly<{ snapshot: Diagnostics }>) {
  return (
    <section className="space-y-1">
      <h4 className="font-medium">Context</h4>
      <p>Messages in latest request: {snapshot.context.messages ?? "Not measured yet"}</p>
      <p>
        Instructions:{" "}
        {snapshot.context.instruction_chars == null
          ? "Not measured"
          : `${snapshot.context.instruction_chars} characters`}
      </p>
      {snapshot.context.messages != null && (
        <p>
          Parts: {snapshot.context.user_parts ?? 0} user, {snapshot.context.system_parts ?? 0} system,{" "}
          {snapshot.context.tool_results ?? 0} tool results, {snapshot.context.responses ?? 0} model responses
        </p>
      )}
      <p>
        Input tokens: {snapshot.context.input_tokens ?? "Not reported"}
        {snapshot.context.window_tokens ? ` / ${snapshot.context.window_tokens}` : ""}
      </p>
      <p className="text-muted-foreground">Context contents and estimated token breakdown are not available.</p>
    </section>
  );
}

function serverToolCount(server: Server): string {
  if (server.gateway_tool_count !== undefined) return `${server.gateway_tool_count} gateway tools`;
  return server.tool_count == null ? "Not offered" : `${server.tool_count} tools`;
}

function ServerList({ snapshot, onSelect }: Readonly<{ snapshot: Diagnostics; onSelect: (key: string) => void }>) {
  return (
    <section className="space-y-1">
      <h4 className="font-medium">Offered servers · {snapshot.servers.filter((item) => item.offered).length}</h4>
      {snapshot.context.messages == null && <p>Not measured yet.</p>}
      {snapshot.servers.map((item) => (
        <Button
          key={`${item.internal}:${item.name}`}
          type="button"
          variant="ghost"
          className="w-full justify-between"
          onClick={() => onSelect(`${item.internal}:${item.name}`)}
        >
          <span className="truncate">{!item.internal && item.name === "Internal" ? "Internal (MCP)" : item.name}</span>
          <span>{serverToolCount(item)}</span>
        </Button>
      ))}
    </section>
  );
}

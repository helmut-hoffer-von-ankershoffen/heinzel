import { ChatDiagnostics } from "@/chat/ChatDiagnostics";
import type { DurableChat } from "@/chat/DurableSession";
import { HeinzelHeader } from "@/chat/HeinzelHeader";
import { TOOL_LOG_ALL, ToolLog } from "@/chat/ToolLog";
import { StopSaid } from "@/chat/TurnEnding";

/** The top of a chat: who it is with, its menu, and what can be opened below that. */
export function SessionHead({ chat }: { chat: DurableChat }) {
  const {
    activity,
    activityLimit,
    answers,
    busy,
    closeDiagnostics,
    diagnostics,
    diagnosticsOpen,
    diagnosticsTrigger,
    handedOver,
    headWaits,
    heinzelName,
    inputSnapshots,
    lastMessage,
    look,
    onClose,
    openCheckIn,
    ownWaits,
    query,
    searchOpen,
    sessionId,
    setActivityLimit,
    setDiagnosticsOpen,
    setSearchOpen,
    setToolLogOpen,
    stopping,
    toolLogOpen,
  } = chat;
  return (
    <>
      <HeinzelHeader
        sessionId={sessionId}
        name={heinzelName}
        look={look}
        busy={busy || handedOver !== null}
        asks={ownWaits === "failed" || headWaits === "failed"}
        locked={busy}
        searchOpen={searchOpen}
        onSearch={() => setSearchOpen((open) => !open)}
        onToolLog={() => setToolLogOpen(true)}
        onCheckIn={query.data ? openCheckIn : undefined}
        diagnosticsOpen={diagnosticsOpen}
        diagnosticsTrigger={diagnosticsTrigger}
        onDiagnostics={() => setDiagnosticsOpen((open) => !open)}
        onClose={onClose}
      />
      {diagnosticsOpen && <ChatDiagnostics turns={diagnostics} onClose={closeDiagnostics} />}
      {toolLogOpen && (
        <ToolLog
          items={activity.isError ? null : activity.data?.items}
          limit={activityLimit}
          onMore={() => setActivityLimit(TOOL_LOG_ALL)}
          reads={inputSnapshots.isError ? null : inputSnapshots.data?.items}
          answers={answers}
          onClose={() => setToolLogOpen(false)}
        />
      )}
      <StopSaid stopping={stopping} last={lastMessage} />
    </>
  );
}

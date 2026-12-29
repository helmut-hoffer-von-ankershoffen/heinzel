import { Settings, X } from "lucide-react";
import { api, authorityMiddleware } from "@/api/client";
import { keys } from "@/api/keys";
import { ActionCard } from "@/chat/ActionCard";
import { DataQuestions } from "@/chat/DataQuestions";
import type { DurableChat } from "@/chat/DurableSession";
import { HeinzelActions } from "@/chat/HeinzelActions";
import { ModelPolicyReviewCard, supportedPolicy } from "@/chat/ModelPolicyReviewCard";
import { ReleaseDraftReviewDetails, releaseDraftReview } from "@/chat/ReleaseDraftActivity";
import { SearchQuestion } from "@/chat/SearchQuestion";
import { result } from "@/chat/sessionQuery";
import { PaneAction } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { JobAsks } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";

function savedWriteDecision(key: string): boolean {
  try {
    return sessionStorage.getItem(key) !== null;
  } catch {
    return true;
  }
}

function recordWriteDecision(key: string): boolean {
  if (savedWriteDecision(key)) return false;
  try {
    sessionStorage.setItem(key, "submitted");
    return sessionStorage.getItem(key) === "submitted";
  } catch {
    return false;
  }
}

function canonical(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(canonical).join(",")}]`;
  if (value && typeof value === "object") {
    return `{${Object.entries(value)
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([key, item]) => `${JSON.stringify(key)}:${canonical(item)}`)
      .join(",")}}`;
  }
  return JSON.stringify(value);
}

/** What stands below the newest message: questions, asks and offers that wait for the person. */
export function SessionCards({ chat }: { chat: DurableChat }) {
  const {
    agentActions,
    agentChat,
    agentChatId,
    agentChatQuery,
    agentChatUnavailable,
    agentPending,
    anew,
    approvalChat,
    approvalChatId,
    approvalQuery,
    authority,
    authorityCurrent,
    authorizeScheduleForMcp,
    busy,
    cards,
    checkIn,
    checkInNeeded,
    checkInShown,
    client,
    closeCheckIn,
    composerInput,
    daemonReadinessMessage,
    daemonStatus,
    decideSchedule,
    draft,
    forgetApprovalChat,
    heinzelName,
    intentNotice,
    look,
    newestKey,
    pending,
    pendingAgentActions,
    pendingApprovalActions,
    proposeCheckIn,
    query,
    readScopedChat,
    recoverAgentProposal,
    recoverSchedule,
    recoveryBlocked,
    rememberChat,
    reviewSchedule,
    runningAgentActions,
    runningApprovalActions,
    scheduleApprovalNeedsAttention,
    scheduleBusy,
    scheduleError,
    scheduleErrorMessage,
    send,
    sendBlocked,
    sessionId,
    setBusy,
    setError,
    setScheduleError,
    setScheduleErrorMessage,
    shareDecision,
    staleApprovalActions,
    storageError,
    uncertainAgentActions,
    uncertainApprovalActions,
    updateComposer,
  } = chat;
  return (
    <>
      {(query.data?.pending_actions ?? []).map((action) => (
        <section
          key={action.id}
          aria-label="Action awaiting review"
          className="space-y-1 rounded border border-border p-3 text-sm"
        >
          <h3 className="font-medium">{action.preview?.title || "Action proposal"}</h3>
          <p>Status: {action.status === "pending" ? "Waiting for approval" : action.status}</p>
          {action.preview?.target && <p>Target: {action.preview.target}</p>}
          {action.preview?.before && <p className="whitespace-pre-wrap">Before: {action.preview.before}</p>}
          {action.preview?.after && <p className="whitespace-pre-wrap">Draft: {action.preview.after}</p>}
          {action.preview?.diff && <p className="whitespace-pre-wrap">Changes: {action.preview.diff}</p>}
          <p>Approval for this durable action is not available here yet.</p>
        </section>
      ))}
      {agentChatId && agentChatQuery.isPending && <p role="status">{t("durable.agentLoading")}</p>}
      {agentChatId && !agentChatQuery.isPending && agentChatUnavailable && (
        <p role="alert">{t("durable.agentUnavailable")}</p>
      )}
      {agentChat?.messages?.map((message) => (
        <p key={`${message.role}-${message.request_id ?? message.at}`} className="whitespace-pre-wrap text-sm">
          <strong>{message.role}:</strong> {message.text || message.detail}
          {message.status && message.status !== "completed" && <span> ({message.status})</span>}
          {message.tools && Object.keys(message.tools).length > 0 && (
            <span className="block">
              Tools used:{" "}
              {Object.entries(message.tools)
                .map(([name, count]) => `${name} (${count})`)
                .join(", ")}
            </span>
          )}
        </p>
      ))}
      {[agentChat, approvalChat]
        .filter((chat, index, all) => chat && all.findIndex((item) => item?.id === chat.id) === index)
        .flatMap((chat) =>
          (chat?.actions ?? []).map((action) => (
            <ModelPolicyReviewCard
              key={`${chat?.id}-${action.id}`}
              action={action}
              reads={[chat?.id === agentChatId ? agentChatQuery : approvalQuery]}
              sessionId={sessionId}
              busy={busy}
              onConfirm={() => {
                if (!chat || busy) return;
                void (async () => {
                  setBusy(true);
                  setError(false);
                  try {
                    const args = action.arguments;
                    if (!args || typeof args.request_id !== "string" || !supportedPolicy(args.review))
                      throw new Error("This model policy cannot be confirmed.");
                    const current = await result(
                      api.GET("/heinzel/model-policy", {
                        params: { query: { session_id: sessionId, request_id: args.request_id } },
                      }),
                    );
                    if (
                      current.session_id !== sessionId ||
                      current.status !== "proposed" ||
                      canonical(current.proposal) !== canonical(args.review) ||
                      !supportedPolicy(current.proposal)
                    )
                      throw new Error("The model policy changed; review it again.");
                    const updated = await result(
                      api.POST("/system/runner/chat/confirm", {
                        params: { query: { session: chat.id, action: action.id } },
                      }),
                    );
                    rememberChat(updated, chat.id);
                  } catch {
                    setError(true);
                    try {
                      const updated = await result(
                        api.GET("/system/runner/chat/show", {
                          params: { query: { session: chat.id } },
                        }),
                      );
                      rememberChat(updated, chat.id);
                    } catch {
                      // Keep the action available for an explicit later inspection, without retrying confirmation.
                    }
                  } finally {
                    setBusy(false);
                  }
                })();
              }}
            />
          )),
        )}
      {/* All that waits for the person: `useCardInView` brings what is new in here into view. */}
      <div ref={cards} className="space-y-3 empty:hidden">
        <DataQuestions
          sessionId={sessionId}
          name={query.data?.name}
          look={look}
          newest={newestKey}
          // An own message that is not settled yet comes first: going on would take its place.
          busy={busy || pending !== null}
          onGoOn={(request) => void send({ ...request, accepted: true })}
        />
        <SearchQuestion
          sessionId={sessionId}
          name={query.data?.name}
          look={look}
          newest={newestKey}
          busy={busy || pending !== null}
          onGoOn={(request) => void send({ ...request, accepted: true })}
        />
        <JobAsks sessionId={sessionId} name={heinzelName} look={look} refresh={newestKey} />
        <HeinzelActions
          sessionId={sessionId}
          name={query.data?.name}
          look={look}
          refresh={newestKey}
          onTell={(words) => {
            // What stands in the field already is never written over.
            const before = draft.trimEnd();
            if (!draft.endsWith(words)) updateComposer({ text: before ? `${before}\n${words}` : words });
            requestAnimationFrame(() => composerInput.current?.focus());
          }}
          onSay={sendBlocked || busy || pending !== null ? undefined : (words) => void send(anew(words))}
        />
      </div>
      {pendingAgentActions.length > 0 && (
        <ol className="space-y-2">
          {pendingAgentActions.map((action) => {
            const isShare = action.operation === "share-draft-link";
            const shareReview = isShare ? releaseDraftReview(action, sessionId) : undefined;
            if (isShare && !shareReview) {
              return (
                <li key={action.id} role="alert">
                  The exact release draft share review is unavailable. Open a fresh review from draft activity.
                </li>
              );
            }
            const decisionKey = isShare ? `hz.draft-share-decision:${sessionId}:${agentChat?.id}:${action.id}` : null;
            if (decisionKey && savedWriteDecision(decisionKey)) {
              return (
                <li key={action.id} className="space-y-2" role="status">
                  <p>Draft share decision submitted. Check the recorded outcome before taking another action.</p>
                  <Button size="sm" variant="outline" disabled={busy} onClick={() => void agentChatQuery.refetch()}>
                    Check outcome
                  </Button>
                </li>
              );
            }
            return (
              <ActionCard
                key={`${agentChat?.id}-${action.id}`}
                action={action}
                reads={[agentChatQuery]}
                busy={busy}
                proposalTitle={isShare ? "Review release draft share" : t("durable.scheduleActionTitle")}
                reviewDetails={shareReview && <ReleaseDraftReviewDetails review={shareReview} />}
                onDecide={(confirm) => {
                  if (!agentChat || busy || (isShare && (!authorityCurrent() || shareDecision.current))) return;
                  if (decisionKey && !recordWriteDecision(decisionKey)) {
                    setScheduleError(true);
                    setScheduleErrorMessage("Couldn’t safely record the draft share decision. No request was sent.");
                    return;
                  }
                  const controller = isShare ? new AbortController() : undefined;
                  if (controller) shareDecision.current = controller;
                  const decisionCurrent = () => !controller || (!controller.signal.aborted && authorityCurrent());
                  const authorityOptions = controller
                    ? { middleware: authorityMiddleware(authority), signal: controller.signal }
                    : {};
                  void (async () => {
                    setBusy(true);
                    try {
                      const updated = await result(
                        confirm
                          ? api.POST("/system/runner/chat/confirm", {
                              params: { query: { session: agentChat.id, action: action.id } },
                              ...authorityOptions,
                            })
                          : api.POST("/system/runner/chat/decline", {
                              params: { query: { session: agentChat.id, action: action.id } },
                              ...authorityOptions,
                            }),
                      );
                      if (!decisionCurrent()) return;
                      if (isShare) {
                        const recorded = updated.actions?.find((item) => item.id === action.id);
                        if (
                          recorded?.module !== action.module ||
                          recorded.operation !== action.operation ||
                          canonical(recorded.arguments) !== canonical(action.arguments)
                        ) {
                          throw new Error("The response did not match the reviewed draft share.");
                        }
                        await client.invalidateQueries({ queryKey: keys.heinzel.releaseDraftActivity.all });
                      }
                      if (!decisionCurrent()) return;
                      rememberChat(updated, agentChat.id);
                      await client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
                    } catch (reason) {
                      if (!decisionCurrent()) return;
                      setScheduleError(true);
                      setScheduleErrorMessage(reason instanceof Error ? reason.message : null);
                      try {
                        const current = await readScopedChat(agentChat.id, controller?.signal);
                        if (!decisionCurrent()) return;
                        rememberChat(current, agentChat.id);
                        await client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
                      } catch {
                        // Keep the recovery link; a later reload reads the same action without replaying it.
                      }
                    } finally {
                      if (!controller || shareDecision.current === controller) {
                        if (controller) shareDecision.current = null;
                        setBusy(false);
                      }
                    }
                  })();
                }}
              />
            );
          })}
        </ol>
      )}
      {agentActions
        .filter((action) => action.operation === "share-draft-link" && ["running", "uncertain"].includes(action.status))
        .map((action) => (
          <div key={action.id} role="status" className="space-y-2 rounded border border-warn p-3 text-sm">
            <p>Draft share outcome is unresolved. Check the recorded outcome before taking another action.</p>
            <Button size="sm" variant="outline" disabled={busy} onClick={() => void agentChatQuery.refetch()}>
              Check outcome
            </Button>
          </div>
        ))}
      {runningAgentActions.map((action) => (
        <div key={`agent-${action.id}`} className="space-y-2 rounded border border-warn p-3 text-sm" role="status">
          <p>{t("durable.proposalInterrupted")}</p>
          <Button type="button" size="sm" disabled={busy} onClick={() => void recoverAgentProposal(action.id)}>
            {t("durable.proposalCheckOutcome")}
          </Button>
        </div>
      ))}
      {uncertainAgentActions.map((action) => (
        <p key={`agent-${action.id}`} className="text-sm text-bad" role="alert">
          {action.result || t("durable.proposalOutcomeUnknown")}
        </p>
      ))}
      {query.data && checkInShown && (
        <section
          ref={checkIn}
          tabIndex={-1}
          aria-label={t("durable.schedule")}
          className="space-y-2 rounded-lg border border-border p-3 outline-none"
        >
          <div className="flex items-center justify-between">
            <h3 className="font-medium">{t("durable.schedule")}</h3>
            {!query.data.schedule && !checkInNeeded && (
              <PaneAction ghost icon={X} onClick={closeCheckIn}>
                {t("durable.scheduleClose")}
              </PaneAction>
            )}
          </div>
          {query.data.schedule ? (
            <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
              <dt>{t("durable.scheduleStatus")}</dt>
              <dd>{query.data.schedule.status}</dd>
              <dt>{t("durable.scheduleCadence")}</dt>
              <dd>{query.data.schedule.summary}</dd>
            </dl>
          ) : (
            <p className="text-sm text-muted-foreground">{t("durable.scheduleEmpty")}</p>
          )}
          {daemonReadinessMessage && (
            <p className="text-sm text-warn" role="status">
              {daemonReadinessMessage}{" "}
              <PaneAction to="/?settings=daemon" icon={Settings} className="align-middle">
                {t("durable.daemonSettings")}
              </PaneAction>
            </p>
          )}
          {query.data.schedule?.status === "active" && daemonStatus.isError && (
            <p className="text-sm text-warn" role="status">
              {t("durable.daemonStatusUnavailable")}{" "}
              <PaneAction to="/?settings=daemon" icon={Settings} className="align-middle">
                {t("durable.daemonSettings")}
              </PaneAction>
            </p>
          )}
          {/* Pause and resume are on the Heinzel's page (Pause or retire); only a proposal is reviewed here. */}
          {query.data.schedule?.status === "proposed" &&
          !scheduleApprovalNeedsAttention &&
          uncertainApprovalActions.length === 0 ? (
            <Button type="button" size="sm" disabled={scheduleBusy} onClick={() => void reviewSchedule()}>
              {scheduleBusy ? t("durable.scheduleWorking") : t("durable.scheduleReview")}
            </Button>
          ) : !query.data.schedule ? (
            <Button
              type="button"
              size="sm"
              disabled={
                scheduleBusy ||
                recoveryBlocked ||
                storageError ||
                agentPending !== null ||
                pendingAgentActions.length > 0 ||
                runningAgentActions.length > 0 ||
                uncertainAgentActions.length > 0
              }
              onClick={() => void proposeCheckIn()}
            >
              {scheduleBusy ? t("durable.scheduleWorking") : t("durable.schedulePropose")}
            </Button>
          ) : null}
          {approvalChat && pendingApprovalActions.length > 0 && (
            <ol className="space-y-2">
              {pendingApprovalActions.map((action) => (
                <ActionCard
                  key={`${approvalChat.id}-${action.id}`}
                  action={action}
                  // It is offered for the schedule as the conversation told it, so both have to be fresh.
                  reads={[approvalQuery, query]}
                  busy={scheduleBusy}
                  proposalTitle={
                    action.arguments?.action === "pause"
                      ? t("durable.pauseActionTitle")
                      : action.arguments?.action === "resume"
                        ? t("durable.resumeActionTitle")
                        : t("durable.scheduleActionTitle")
                  }
                  onDecide={(confirm) => void decideSchedule(action.id, confirm)}
                  onAuthorizeMcp={
                    action.arguments?.action === "pause" ? undefined : () => void authorizeScheduleForMcp(action.id)
                  }
                />
              ))}
            </ol>
          )}
          {staleApprovalActions.map((action) => (
            <div key={action.id} className="space-y-2 rounded border border-warn p-3 text-sm" role="alert">
              <p>{t("durable.scheduleReviewStale")}</p>
              <Button
                type="button"
                size="sm"
                variant="outline"
                disabled={scheduleBusy}
                onClick={() => void decideSchedule(action.id, false)}
              >
                {t("durable.scheduleDiscardStale")}
              </Button>
            </div>
          ))}
          {runningApprovalActions.map((action) => (
            <div key={action.id} className="space-y-2 rounded border border-warn p-3 text-sm" role="status">
              <p>{t("durable.scheduleApprovalInterrupted")}</p>
              <Button type="button" size="sm" disabled={scheduleBusy} onClick={() => void recoverSchedule(action.id)}>
                {scheduleBusy ? t("durable.scheduleWorking") : t("durable.scheduleCheckOutcome")}
              </Button>
            </div>
          ))}
          {uncertainApprovalActions.length > 0 && (
            <div className="space-y-2" role="alert">
              {uncertainApprovalActions.map((action) => (
                <p key={action.id} className="text-sm text-bad">
                  {action.result || t("durable.scheduleOutcomeUnknown")}
                </p>
              ))}
              <Button type="button" size="sm" variant="outline" onClick={forgetApprovalChat}>
                {t("durable.scheduleRecoveryAcknowledged")}
              </Button>
            </div>
          )}
          {approvalChatId && approvalQuery.isPending && <p role="status">{t("durable.scheduleLoadingReview")}</p>}
          {approvalChatId && !approvalQuery.isPending && !approvalChat && (
            <p role="alert">{t("durable.scheduleReviewFailed")}</p>
          )}
          {intentNotice && <p role="status">{t("durable.scheduleIntentPrepared")}</p>}
          {scheduleError && <p role="alert">{scheduleErrorMessage || t("durable.scheduleFailed")}</p>}
        </section>
      )}
    </>
  );
}

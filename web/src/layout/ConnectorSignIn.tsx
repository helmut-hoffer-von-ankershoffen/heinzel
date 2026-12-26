import { useIsMutating, useMutation, useMutationState, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { api, authorityMiddleware, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { askDoctorAgain, signInFlowMissing, useConnectorAccess, useSignInFlow } from "@/api/queries";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";

const OUTCOME = {
  succeeded: "signIn.ended.succeeded",
  failed: "signIn.ended.failed",
  cancelled: "signIn.ended.cancelled",
  "timed-out": "signIn.ended.timedOut",
} as const;

// The one-click Google choice: every read and write permission, named here so it is never implied.
const GOOGLE_READ_WRITE = new Set([
  "docs-read",
  "calendar-read",
  "mail-read",
  "calendar-write",
  "docs-write",
  "mail-write",
]);

export function ConnectorSignIn({ name, title }: Readonly<{ name: string; title: string }>) {
  const epoch = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  // The picked permissions belong to one provider under one authority.
  return <SignIn key={`${epoch}:${name}`} name={name} title={title} epoch={epoch} />;
}

function SignIn({ name, title, epoch }: Readonly<{ name: string; title: string; epoch: number }>) {
  const local = isLocalServer();
  const google = name === "google";
  const [customize, setCustomize] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const focusProgress = useRef(false);
  const client = useQueryClient();
  // Others ask the vendor once (live), so permissions a feature needs and lacks are known, not guessed.
  const access = useConnectorAccess(local ? name : null, epoch, !google);
  const key = ["system", "connector", "connect", name, epoch];
  const pending = useIsMutating({ mutationKey: key, exact: true }) > 0;
  // Both calendar surfaces can reopen a sign-in this browser started under the same authority.
  const flowIds = useMutationState({
    filters: { mutationKey: key, exact: true, status: "success" },
    select: ({ state }) => (state.data as { id: string } | undefined)?.id,
  });
  const id = local ? flowIds.at(-1) : undefined;
  const flow = useSignInFlow(id ?? null, epoch);
  const connect = useMutation({
    mutationKey: key,
    // Keep the browser's flow id across pane changes for the server's 15-minute consent window.
    gcTime: 16 * 60 * 1000,
    mutationFn: (allow?: string[]) =>
      unwrap(
        api.POST("/system/connector/connect", {
          body: allow ? { name, allow, wait: false } : { name, wait: false },
          middleware: authorityMiddleware(epoch),
        }),
      ),
  });
  const step = useMutation({
    mutationFn: ({ action, id, epoch }: { action: "open" | "cancel"; id: string; epoch: number }) =>
      unwrap(api.POST(`/system/connector/${action}`, { body: { flow: id }, middleware: authorityMiddleware(epoch) })),
    onSuccess: () => void flow.refetch(),
  });
  const missing = signInFlowMissing(flow.error);
  const state = flow.data?.state;
  const running =
    id && !missing && (state === undefined || state === "waiting" || state === "starting") ? { id, epoch } : null;
  const active = running !== null;
  useEffect(() => {
    if (active && focusProgress.current) {
      focusProgress.current = false;
      if (document.activeElement === document.body) statusRef.current?.focus({ preventScroll: true });
    }
  }, [active]);
  const outcome = state && state !== "starting" && state !== "waiting" ? OUTCOME[state] : null;
  useEffect(() => {
    if (state === "succeeded") {
      askDoctorAgain(client);
      void client.invalidateQueries({ queryKey: ["system", "connector", "list"] });
      void client.invalidateQueries({ queryKey: keys.system.connector.accesses });
      void client.invalidateQueries({ queryKey: ["org", "calendar"] });
      void client.invalidateQueries({ queryKey: ["org", "agenda"] });
    }
  }, [state, client]);

  const grants = access.data?.status.grants ?? [];
  const googleReadWrite = grants.flatMap(({ grant }) => (GOOGLE_READ_WRITE.has(grant.id) ? [grant.id] : []));
  const readWriteAvailable = googleReadWrite.length === GOOGLE_READ_WRITE.size;
  const holdsOrNeeds = grants.some(
    ({ grant, state, needed }) => state === "granted" || needed || (grant.default && state === "unknown"),
  );
  const toolReady = google ? access.data?.status.tool === "ready" : access.data?.status.tool !== "missing";
  // Signed in, but what is in use now needs a permission the vendor has not given: one click asks for exactly those.
  const lacking = access.data?.status.signed_in
    ? grants.filter(({ state, needed }) => needed && state === "missing").map(({ grant }) => grant)
    : [];
  const status = access.data?.status;
  const chooseReadWrite = google && !customize;
  const start = (event: { currentTarget: Element }) => {
    focusProgress.current = document.activeElement === event.currentTarget;
    step.reset();
    if (!google) connect.mutate(undefined);
    else connect.mutate(chooseReadWrite ? googleReadWrite : selected);
  };

  if (!local) return <p>{t("signIn.otherDevice", { title })}</p>;
  return (
    <div className="space-y-2">
      {outcome && !missing && !connect.isError && <p role="status">{flow.data?.message || t(outcome)}</p>}
      {connect.isError && <p role="alert">{t("signIn.couldNotStart", { title })}</p>}
      {flow.isError && (
        <p role="alert">{t(missing ? "calendar.signInFlowMissing" : "calendar.signInStatusUnavailable")}</p>
      )}
      {step.isError && <p role="alert">{t("calendar.signInActionFailed")}</p>}
      {running ? (
        <>
          <p ref={statusRef} role="status" tabIndex={-1}>
            {t(state === "waiting" ? "signIn.waiting" : "signIn.starting", { title })}
          </p>
          {state === "waiting" && flow.data?.progress?.code?.trim() && (
            <p className="break-words">
              {t("signIn.enterCode", { title })} <code>{flow.data.progress.code}</code>
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {state === "waiting" && flow.data?.progress && (
              <Button
                type="button"
                className="min-h-11 min-w-11"
                disabled={step.isPending}
                onClick={() => step.mutate({ action: "open", ...running })}
              >
                {t("signIn.openPage", { title })}
              </Button>
            )}
            <Button
              type="button"
              className="min-h-11 min-w-11"
              variant="outline"
              disabled={step.isPending}
              onClick={() => step.mutate({ action: "cancel", ...running })}
            >
              {t("signIn.cancel")}
            </Button>
          </div>
        </>
      ) : (
        <>
          {google && access.isPending && <p role="status">{t("signIn.accessLoading")}</p>}
          {google && access.isError && <p role="alert">{t("signIn.accessFailed")}</p>}
          {status?.problem && <p>{status.problem}</p>}
          {status?.install && <p>{status.install}</p>}
          {status?.configure && (
            <div className="space-y-1">
              <p className="font-medium">{t("signIn.configureTitle", { title })}</p>
              <p className="break-words">{status.configure}</p>
              {status.configure_url && (
                <PaneActions>
                  <PaneAction icon={ExternalLink} href={status.configure_url}>
                    {t("signIn.configureLink", { title })}
                  </PaneAction>
                </PaneActions>
              )}
            </div>
          )}
          {lacking.length > 0 && (
            <div className="space-y-2">
              <p className="font-medium">{t("signIn.missingTitle", { title })}</p>
              <p className="text-muted-foreground">{t("signIn.missingHint", { title })}</p>
              <ul className="list-disc space-y-1 pl-5">
                {lacking.map((grant) => (
                  <li key={grant.id}>
                    <span className="font-medium">{grant.title}</span>
                    {grant.scopes?.length ? (
                      <span className="text-muted-foreground"> ({grant.scopes.join(", ")})</span>
                    ) : null}
                    <span className="block text-muted-foreground">{grant.explanation}</span>
                  </li>
                ))}
              </ul>
              <Button
                type="button"
                className="min-h-11 min-w-11"
                disabled={pending || !toolReady}
                onClick={(event) => {
                  focusProgress.current = document.activeElement === event.currentTarget;
                  step.reset();
                  connect.mutate(lacking.map((grant) => grant.id));
                }}
              >
                {t("signIn.allowMissing", { title })}
              </Button>
            </div>
          )}
          {chooseReadWrite && access.data && <p className="text-muted-foreground">{t("signIn.googleReadWriteHint")}</p>}
          {google && customize && access.data && (
            <fieldset disabled={pending} className="space-y-2">
              <legend className="font-medium">{t("signIn.permissions", { title })}</legend>
              <p className="text-muted-foreground">{t("signIn.googleSelectHint")}</p>
              {grants.map(({ grant, state, needed }) => {
                const required =
                  state === "granted" ||
                  needed ||
                  (grant.default && state === "unknown") ||
                  (grant.default && !holdsOrNeeds && selected.length === 0);
                return (
                  <label key={grant.id} className="flex min-h-11 items-start gap-2">
                    <input
                      type="checkbox"
                      className="mt-1 size-5"
                      checked={required || selected.includes(grant.id)}
                      disabled={required}
                      onChange={(event) =>
                        setSelected((old) =>
                          event.target.checked ? [...old, grant.id] : old.filter((id) => id !== grant.id),
                        )
                      }
                    />
                    <span>
                      <span className="font-medium">{grant.title}</span>
                      <span className="block text-muted-foreground">{grant.explanation}</span>
                    </span>
                  </label>
                );
              })}
            </fieldset>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              className="min-h-11 min-w-11"
              disabled={
                pending ||
                (google ? !access.data || !toolReady || (chooseReadWrite && !readWriteAvailable) : !toolReady)
              }
              onClick={start}
            >
              {t(google ? (customize ? "signIn.googleSelected" : "signIn.googleReadWrite") : "signIn.button", {
                title,
              })}
            </Button>
            {google && access.data && (
              <Button
                type="button"
                className="min-h-11 min-w-11"
                variant="outline"
                disabled={pending}
                onClick={() => setCustomize(!customize)}
              >
                {t(customize ? "signIn.googleUseReadWrite" : "signIn.googleCustomize")}
              </Button>
            )}
          </div>
        </>
      )}
    </div>
  );
}

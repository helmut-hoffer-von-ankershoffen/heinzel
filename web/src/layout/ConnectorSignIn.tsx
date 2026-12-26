import { useIsMutating, useMutation, useMutationState, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { askAfresh } from "@/api/afresh";
import { api, authorityMiddleware, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { signInFlowMissing, useConnectorAccess, useSignInFlow } from "@/api/queries";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { announceSignedIn } from "./signedIn";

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

type Props = Readonly<{
  name: string;
  title: string;
  /** On a card that already says what is wrong: one button with the usual permissions, no choice of them. */
  brief?: boolean;
}>;

/**
 * One press signs a connector in: hz starts the vendor's own step and opens its page on the computer hz runs on, where
 * the vendor's answer goes. At another device the words name that computer; the page there is all that is left to do.
 */
export function ConnectorSignIn({ name, title, brief = false }: Props) {
  const epoch = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  // The picked permissions belong to one provider under one authority.
  return <SignIn key={`${epoch}:${name}`} name={name} title={title} brief={brief} epoch={epoch} />;
}

function SignIn({ name, title, brief = false, epoch }: Props & Readonly<{ epoch: number }>) {
  const local = isLocalServer();
  const google = name === "google";
  const [customize, setCustomize] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const focusProgress = useRef(false);
  const client = useQueryClient();
  // Others ask the vendor once (live), so permissions a feature needs and lacks are known, not guessed. A card asks
  // nobody: it only offers the way back in.
  const access = useConnectorAccess(name, epoch, !google && !brief);
  const key = ["system", "connector", "connect", name, epoch];
  const pending = useIsMutating({ mutationKey: key, exact: true }) > 0;
  // Both calendar surfaces can reopen a sign-in this browser started under the same authority.
  const flowIds = useMutationState({
    filters: { mutationKey: key, exact: true, status: "success" },
    select: ({ state }) => (state.data as { id: string } | undefined)?.id,
  });
  // One started at another device goes on here: the person walks to the computer, or back to the tablet. It counts
  // unless one from here runs.
  const own = flowIds.at(-1);
  const ownState = useSignInFlow(own ?? null, epoch).data?.state;
  const other = access.data?.flow;
  const elsewhere = other && !(other.state in OUTCOME) ? other.id : undefined;
  const id = own && !(ownState && ownState in OUTCOME) ? own : (elsewhere ?? own);
  const flow = useSignInFlow(id ?? null, epoch);
  const connect = useMutation({
    mutationKey: key,
    // Keep the browser's flow id across pane changes for the server's 15-minute consent window.
    gcTime: 16 * 60 * 1000,
    mutationFn: (allow?: string[]) =>
      unwrap(
        api.POST("/system/connector/connect", {
          body: allow ? { name, allow, wait: false, show: true } : { name, wait: false, show: true },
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
  // Everything that waited for this sign-in is read again; until then its card says so instead of asking once more.
  const [again, setAgain] = useState(false);
  useEffect(() => {
    if (state !== "succeeded" || !id || !announceSignedIn(id, title)) return;
    setAgain(true);
    // hz keeps the calendar's last answer for a moment, and that one still says that nobody is signed in.
    const answered = askAfresh();
    void Promise.all(
      [keys.org.all, keys.system.doctor, keys.system.connector.list, keys.system.connector.accesses].map((queryKey) =>
        client.invalidateQueries({ queryKey }),
      ),
    ).finally(() => {
      answered();
      setAgain(false);
    });
  }, [state, id, title, client]);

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
  const computer = access.data?.computer || t("signIn.thatComputer");
  const progress = state === "waiting" ? flow.data?.progress : undefined;
  // A page with a code can be answered anywhere; every other one only where the vendor's answer arrives.
  const anywhere = progress?.finish_on === "anywhere";
  const where = !progress
    ? null
    : anywhere
      ? t("signIn.waitingAnywhere", { title })
      : flow.data?.opened === true
        ? t(local ? "signIn.waitingHere" : "signIn.waitingThere", { title, computer })
        : flow.data?.opened === false
          ? t("signIn.notOpened", { computer })
          : t("signIn.waiting", { title });
  const start = (event: { currentTarget: Element }) => {
    focusProgress.current = document.activeElement === event.currentTarget;
    step.reset();
    if (!google) connect.mutate(undefined);
    else connect.mutate(chooseReadWrite ? googleReadWrite : selected);
  };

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
            {where ?? t("signIn.starting", { title })}
          </p>
          {progress?.code?.trim() && (
            <p className="break-words">
              {t("signIn.enterCode", { title })} <code>{progress.code}</code>
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {progress && anywhere && (
              <PaneAction icon={ExternalLink} href={progress.url}>
                {t("signIn.openPage", { title })}
              </PaneAction>
            )}
            {progress && !anywhere && (
              <Button
                type="button"
                className="min-h-11 min-w-11"
                disabled={step.isPending}
                onClick={() => step.mutate({ action: "open", ...running })}
              >
                {t(flow.data?.opened === true ? "signIn.openAgain" : "signIn.openPage", { title })}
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
      ) : again ? (
        <p className="text-muted-foreground">{t("signIn.readingAgain")}</p>
      ) : (
        <>
          {google && access.isPending && <p role="status">{t("signIn.accessLoading")}</p>}
          {google && access.isError && <p role="alert">{t("signIn.accessFailed")}</p>}
          {/* The card around it has said that it ended; why it ends every week is news, and belongs to the advice. */}
          {status?.problem && !(brief && status.tool === "ready" && !status.configure) && <p>{status.problem}</p>}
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
          {chooseReadWrite && access.data && (
            <p className="text-muted-foreground">
              {t(brief ? "signIn.googleReadWriteBrief" : "signIn.googleReadWriteHint")}
            </p>
          )}
          {!local && access.data && (
            <p className="text-muted-foreground">{t("signIn.opensThere", { title, computer })}</p>
          )}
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
              {t(
                google && !brief ? (customize ? "signIn.googleSelected" : "signIn.googleReadWrite") : "signIn.button",
                { title },
              )}
            </Button>
            {google && !brief && access.data && (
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

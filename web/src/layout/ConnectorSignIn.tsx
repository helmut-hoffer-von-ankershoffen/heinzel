import { type QueryClient, useIsMutating, useMutation, useMutationState, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { askAfresh } from "@/api/afresh";
import { ApiError, api, authorityMiddleware, type SchemaSignInSecret, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { signInFlowMissing, useConnectorAccess, useSignInFlow } from "@/api/queries";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { ConnectorFields, isWholeSignIn } from "./ConnectorFields";
import { announceSignedIn } from "./signedIn";
import { asksInWords, firstChoice, thingsOf } from "./signInAsks";

const OUTCOME = {
  succeeded: "signIn.ended.succeeded",
  failed: "signIn.ended.failed",
  cancelled: "signIn.ended.cancelled",
  "timed-out": "signIn.ended.timedOut",
} as const;

/** Forget the sign-in this browser started for an account, so that it is not taken for the next one's of that name. */
export function forgetSignIn(client: QueryClient, name: string, epoch: number, account: string) {
  const cache = client.getMutationCache();
  const mutationKey = keys.system.connector.connect(name, epoch, account);
  for (const done of cache.findAll({ mutationKey, exact: true })) cache.remove(done);
}

type Props = Readonly<{
  name: string;
  title: string;
  /** On a card that already says what is wrong: only the way back in. */
  brief?: boolean;
  /** Another of the connector's accounts, by the person's name for it; a new name adds one. Its own without. */
  account?: string;
  onSignedIn?: () => void;
}>;

/**
 * One press signs a connector in: hz starts the vendor's own step and opens its page on the computer hz runs on, where
 * the vendor's answer goes. At another device the words name that computer; the page there is all that is left to do.
 */
export function ConnectorSignIn({ account = "", ...props }: Props) {
  const epoch = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  // The picked permissions belong to one account of one provider under one authority.
  return <SignIn key={`${epoch}:${props.name}:${account}`} {...props} account={account} epoch={epoch} />;
}

function SignIn({
  name,
  title,
  brief = false,
  account,
  epoch,
  onSignedIn,
}: Props & Readonly<{ account: string; epoch: number }>) {
  const local = isLocalServer();
  const google = name === "google";
  const [customize, setCustomize] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const statusRef = useRef<HTMLParagraphElement>(null);
  const focusProgress = useRef(false);
  const signedIn = useRef(onSignedIn);
  signedIn.current = onSignedIn;
  const client = useQueryClient();
  // Others ask the vendor once (live), so permissions a feature needs and lacks are known, not guessed. A card asks
  // nobody: it only offers the way back in.
  const access = useConnectorAccess(name, epoch, !google && !brief, account);
  const key = keys.system.connector.connect(name, epoch, account);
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
          body: { name, wait: false, show: true, ...(allow && { allow }), ...(account && { account }) },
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
  const who = flow.data?.account ?? "";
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
    if (state !== "succeeded" || !id || !announceSignedIn(id, title, who)) return;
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
    if (account) forgetSignIn(client, name, epoch, account); // its row says it from here on
    signedIn.current?.();
  }, [state, id, title, who, client, name, epoch, account]);

  const grants = access.data?.status.grants ?? [];
  const holdsOrNeeds = grants.some(
    ({ grant, state, needed }) => state === "granted" || needed || (grant.default && state === "unknown"),
  );
  const toolReady = google ? access.data?.status.tool === "ready" : access.data?.status.tool !== "missing";
  // Signed in, but what is in use now needs a permission the vendor has not given: one click asks for exactly those.
  const lacking = access.data?.status.signed_in
    ? grants.filter(({ state, needed }) => needed && state === "missing").map(({ grant }) => grant)
    : [];
  const status = access.data?.status;
  // One press asks for what was allowed last time, and the line above it says so. When nobody knows what that was, the
  // person chooses first: a new sign-in takes away whatever it does not ask for.
  const required = ({ grant, state, needed }: (typeof grants)[number]) =>
    state === "granted" ||
    needed ||
    (grant.default && state === "unknown") ||
    (grant.default && !holdsOrNeeds && selected.length === 0);
  const asks = access.data?.asks ?? [];
  const chosen = grants.filter((entry) =>
    customize ? required(entry) || selected.includes(entry.grant.id) : asks.includes(entry.grant.id),
  );
  const askedFor = asksInWords(chosen.map(({ grant }) => grant));
  const choice = customize || access.data?.remembered ? null : firstChoice(grants, asks);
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
  const fields = access.data?.fields ?? [];
  const enterFields = fields.length > 0 && (
    <ConnectorFields
      name={name}
      title={title}
      account={account}
      epoch={epoch}
      fields={fields}
      onEntered={isWholeSignIn(fields) ? onSignedIn : undefined}
    />
  );
  const start = (event: { currentTarget: Element }, allow?: string[]) => {
    focusProgress.current = document.activeElement === event.currentTarget;
    step.reset();
    connect.mutate(allow ?? (customize ? chosen.map(({ grant }) => grant.id) : undefined));
  };
  const ready = toolReady && !pending && (!google || access.data !== undefined);
  // What was allowed last time is ticked already, so that a change starts from there.
  const choose = () => {
    if (!customize) setSelected(asks);
    setCustomize(!customize);
  };

  // Every account is one the person added: each signs in on its own row, and the connector has nothing to sign in to.
  const accounts = access.data?.accounts ?? [];
  if (!account && accounts.length > 0 && !accounts.some(({ first }) => first)) return null;
  // What is typed here, such as a password, is typed on the computer that keeps it.
  if (isWholeSignIn(fields) && !local) return <p>{t("signIn.otherDevice", { title })}</p>;
  if (isWholeSignIn(fields))
    return (
      <div className="space-y-2">
        {status?.problem && <p>{status.problem}</p>}
        {enterFields}
      </div>
    );
  return (
    <div className="space-y-2">
      {outcome && !missing && !connect.isError && (
        <p role="status" className="wrap-anywhere">
          {flow.data?.message || t(outcome)}
          {who && !flow.data?.message?.includes(who) && ` ${t("signIn.account", { account: who })}`}
        </p>
      )}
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
          {/* Such a secret is the connector's own, so none is asked for in the row of another of its accounts. */}
          {!account &&
            status?.secrets?.map((secret) => (
              <SignInSecretField key={secret.name} connector={name} secret={secret} epoch={epoch} />
            ))}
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
          {account && <p className="text-muted-foreground">{t("signIn.chooseAccount", { title, account })}</p>}
          {choice ? (
            <div className="space-y-1">
              <p className="font-medium">{t("signIn.which")}</p>
              <p className="text-muted-foreground">
                {t("signIn.whichFor", { things: thingsOf(choice.read) })}
                {choice.left.length > 0 && ` ${t("signIn.leftOut", { things: thingsOf(choice.left) })}`}
              </p>
            </div>
          ) : askedFor ? (
            <p className="flex flex-wrap items-center gap-x-1 text-muted-foreground">
              <span>{askedFor} ·</span>
              <Button
                type="button"
                className="min-h-11 min-w-11 px-2"
                variant="ghost"
                disabled={pending}
                aria-expanded={customize}
                aria-label={t("signIn.changeAria", { title })}
                onClick={choose}
              >
                {t("signIn.change")}
              </Button>
            </p>
          ) : null}
          {!local && access.data && (
            <p className="text-muted-foreground">{t("signIn.opensThere", { title, computer })}</p>
          )}
          {customize && access.data && (
            <fieldset disabled={pending} className="space-y-2">
              <legend className="font-medium">{t("signIn.permissions", { title })}</legend>
              <p className="text-muted-foreground">{t("signIn.changeHint")}</p>
              {grants.map((entry) => {
                const { grant } = entry;
                const fixed = required(entry);
                return (
                  <label key={grant.id} className="flex min-h-11 items-start gap-2">
                    <input
                      type="checkbox"
                      className="mt-1 size-5"
                      checked={fixed || selected.includes(grant.id)}
                      disabled={fixed}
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
            {choice ? (
              <>
                <Button
                  type="button"
                  className="min-h-11 min-w-11"
                  disabled={!ready}
                  aria-label={t("signIn.readOnlyAria", { title })}
                  onClick={(event) =>
                    start(
                      event,
                      choice.read.map(({ id }) => id),
                    )
                  }
                >
                  {t("signIn.readOnly")}
                </Button>
                <Button
                  type="button"
                  className="min-h-11 min-w-11"
                  disabled={!ready}
                  aria-label={t("signIn.readAndChangeAria", { title })}
                  onClick={(event) =>
                    start(
                      event,
                      choice.change.map(({ id }) => id),
                    )
                  }
                >
                  {t("signIn.readAndChange")}
                </Button>
                <Button
                  type="button"
                  className="min-h-11 min-w-11"
                  variant="ghost"
                  disabled={pending}
                  aria-label={t("signIn.eachAria", { title })}
                  onClick={choose}
                >
                  {t("signIn.each")}
                </Button>
              </>
            ) : (
              <Button
                type="button"
                className="min-h-11 min-w-11"
                disabled={!ready || (customize && !chosen.length)}
                onClick={(event) => start(event)}
              >
                {t("signIn.button", { title })}
              </Button>
            )}
          </div>
          {enterFields && local && (
            <details>
              <summary className="min-h-11 cursor-pointer py-2 font-medium">
                {t("signIn.fieldsOptional", { title })}
              </summary>
              {enterFields}
            </details>
          )}
        </>
      )}
    </div>
  );
}

/** A secret copied from the vendor's page: sent once to the credential store, never read back. */
function SignInSecretField({
  connector,
  secret,
  epoch,
}: Readonly<{ connector: string; secret: SchemaSignInSecret; epoch: number }>) {
  const client = useQueryClient();
  const [value, setValue] = useState("");
  // Not a query mutation: its cache would keep the typed value.
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState("");
  const save = async () => {
    setSaving(true);
    setFailed("");
    try {
      await unwrap(
        api.POST("/system/connector/store-secret", {
          body: { name: connector, secret: secret.name, value },
          middleware: authorityMiddleware(epoch),
        }),
      );
      setValue("");
      void client.invalidateQueries({ queryKey: keys.system.connector.accesses });
    } catch (error) {
      const said = error instanceof ApiError && !/^HTTP \d+$/.test(error.message);
      setFailed(said ? error.message : t("signIn.secretFailed"));
    } finally {
      setSaving(false);
    }
  };
  return (
    <form
      className="space-y-1"
      onSubmit={(event) => {
        event.preventDefault();
        if (value.trim()) void save();
      }}
    >
      <label className="flex flex-col gap-1">
        <span className="font-medium">{secret.title}</span>
        {secret.hint && <span className="text-muted-foreground">{secret.hint}</span>}
        <input
          type="password"
          autoComplete="off"
          spellCheck={false}
          value={value}
          onChange={(event) => setValue(event.target.value)}
          className="min-h-11 rounded-md border border-border bg-background px-2 font-mono text-ui-sm"
        />
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="outline" className="min-h-11" disabled={!value.trim() || saving}>
          {t("signIn.secretSave")}
        </Button>
        {secret.stored && <span className="text-muted-foreground">{t("signIn.secretStored")}</span>}
        {failed && <span role="alert">{failed}</span>}
      </div>
    </form>
  );
}

// The accounts a connector reads at once, such as Private and Family: their names, a new one, and which one to remove.
// Only for a connector that can have several (`Access.accounts`); each signs in on the vendor's page as the first does.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Pencil, Plus, Trash2 } from "lucide-react";
import { type FormEvent, useId, useRef, useState, useSyncExternalStore } from "react";
import { api, authorityMiddleware, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { useConnectorAccess } from "@/api/queries";
import { authorityEpoch, subscribeAuthority } from "@/api/token";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/heinzel/page/ConfirmDialog";
import { t } from "@/i18n";
import { ConnectorSignIn, forgetSignIn } from "./ConnectorSignIn";

/** What is open: the name of an account to come, its sign-in, or one account's new name or sign-in. */
type Open = { what: "name" } | { what: "signIn" | "rename"; account: string } | null;

function NameForm({
  start = "",
  taken,
  save,
  onName,
  onCancel,
}: Readonly<{
  start?: string;
  taken: string[];
  save: string;
  onName: (name: string) => void;
  onCancel: () => void;
}>) {
  const field = useId();
  const [draft, setDraft] = useState(start);
  const name = draft.trim();
  const other = taken.find((each) => each !== start && each.toLowerCase() === name.toLowerCase());
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (name && !other) onName(name);
  };
  return (
    <form onSubmit={submit} className="space-y-2">
      <label htmlFor={field} className="block font-medium">
        {t("connectors.accountName")}
      </label>
      <input
        id={field}
        // biome-ignore lint/a11y/noAutofocus: the person just pressed the button that opens this one field
        autoFocus
        value={draft}
        maxLength={40}
        autoComplete="off"
        placeholder={t("connectors.accountNameHint")}
        onChange={(event) => setDraft(event.target.value)}
        className="h-11 w-full max-w-sm rounded-lg border border-border bg-card px-3"
      />
      {other && <p role="alert">{t("connectors.accountTaken", { name: other })}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" className="min-h-11 min-w-11" disabled={!name || Boolean(other)}>
          {save}
        </Button>
        <Button type="button" variant="outline" className="min-h-11 min-w-11" onClick={onCancel}>
          {t("connectors.accountCancel")}
        </Button>
      </div>
    </form>
  );
}

export function ConnectorAccounts({ name, title }: Readonly<{ name: string; title: string }>) {
  const epoch = useSyncExternalStore(subscribeAuthority, authorityEpoch);
  const client = useQueryClient();
  // The same read as the sign-in above it, so it costs no second one.
  const access = useConnectorAccess(name, epoch, name !== "google");
  const [open, setOpen] = useState<Open>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [said, setSaid] = useState("");
  const opener = useRef<HTMLElement | null>(null);
  const change = useMutation({
    mutationFn: ({ account, to }: { account: string; to?: string }) =>
      to === undefined
        ? unwrap(
            api.POST("/system/connector/disconnect", {
              body: { name, account },
              middleware: authorityMiddleware(epoch),
            }),
          )
        : unwrap(
            api.POST("/system/connector/rename", {
              body: { name, account, to },
              middleware: authorityMiddleware(epoch),
            }),
          ),
    onSuccess: (done, { account }) => {
      setSaid(done.message ?? "");
      setOpen(null);
      // Its sign-in here is over: another account of this name, even the same one again, has not signed in yet.
      forgetSignIn(client, name, epoch, account);
    },
    // Also after a refusal: it may be gone from the list although its sign-in could not be deleted.
    onSettled: () => {
      setRemoving(null);
      for (const queryKey of [
        keys.system.connector.accesses,
        keys.system.connector.list,
        keys.system.config.show, // the first and the last account change what serves mail
        ["org", "calendar"],
        ["org", "agenda"],
      ])
        void client.invalidateQueries({ queryKey });
    },
  });
  const accounts = access.data?.accounts ?? [];
  if (!accounts.length) return null;
  const names = accounts.map((account) => account.name);
  const show = (next: Open) => {
    setSaid("");
    change.reset();
    setOpen(next);
  };
  const isNew = open?.what === "signIn" && !names.includes(open.account);
  return (
    <section className="mt-4 space-y-2 border-t border-border pt-3">
      <h4 className="font-medium">{t("connectors.accounts")}</h4>
      {accounts.length > 1 && <p className="text-muted-foreground">{t("connectors.accountsHint")}</p>}
      <ul className="space-y-2">
        {accounts.map((account) => (
          <li key={account.name} className="space-y-2">
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <p className="font-medium wrap-anywhere">{account.name}</p>
                {account.account && <p className="text-muted-foreground wrap-anywhere">{account.account}</p>}
              </div>
              <div data-row-actions="" className="flex shrink-0">
                <Button
                  type="button"
                  variant="ghost"
                  className="size-11"
                  aria-label={t("connectors.accountRename", { name: account.name })}
                  onClick={() => show({ what: "rename", account: account.name })}
                >
                  <Pencil aria-hidden />
                </Button>
                {!account.first && (
                  <Button
                    type="button"
                    variant="ghost"
                    className="size-11 text-destructive"
                    aria-label={t("connectors.accountRemove", { name: account.name })}
                    onClick={(event) => {
                      opener.current = event.currentTarget;
                      show(null);
                      setRemoving(account.name);
                    }}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                )}
              </div>
            </div>
            {!account.first && account.signed_in === false && open?.what !== "signIn" && (
              <div className="space-y-2">
                <p>{t("connectors.accountEnded")}</p>
                <Button
                  type="button"
                  variant="outline"
                  className="min-h-11"
                  onClick={() => show({ what: "signIn", account: account.name })}
                >
                  {t("connectors.accountSignIn")}
                </Button>
              </div>
            )}
            {open?.what === "rename" && open.account === account.name && (
              <NameForm
                start={account.name}
                taken={names}
                save={t("connectors.accountSave")}
                onName={(to) => change.mutate({ account: account.name, to })}
                onCancel={() => show(null)}
              />
            )}
            {open?.what === "signIn" && open.account === account.name && (
              <ConnectorSignIn name={name} title={title} account={account.name} onSignedIn={() => show(null)} />
            )}
          </li>
        ))}
      </ul>
      {said && <p role="status">{said}</p>}
      {change.isError && (
        <p role="alert" className="wrap-anywhere">
          {change.error.message || t("connectors.accountFailed")}
        </p>
      )}
      {open?.what === "name" && (
        <NameForm
          taken={names}
          save={t("connectors.accountNext")}
          onName={(account) => show({ what: "signIn", account })}
          onCancel={() => show(null)}
        />
      )}
      {isNew && (
        <div className="space-y-2">
          <p className="font-medium">{open.account}</p>
          <ConnectorSignIn
            name={name}
            title={title}
            account={open.account}
            onSignedIn={() => {
              show(null);
              setSaid(t("connectors.accountAdded", { name: open.account }));
            }}
          />
        </div>
      )}
      {open === null && (
        <Button type="button" variant="outline" className="min-h-11" onClick={() => show({ what: "name" })}>
          <Plus aria-hidden />
          {t("connectors.accountAdd")}
        </Button>
      )}
      {removing !== null && (
        <ConfirmDialog
          title={t("connectors.accountRemoveTitle", { name: removing })}
          confirm={t("connectors.accountRemove", { name: removing })}
          cancel={t("connectors.accountKeep")}
          opener={opener}
          busy={change.isPending}
          destructive
          onConfirm={() => change.mutate({ account: removing })}
          onCancel={() => setRemoving(null)}
        >
          <p>{t("connectors.accountRemoveBody")}</p>
        </ConfirmDialog>
      )}
    </section>
  );
}

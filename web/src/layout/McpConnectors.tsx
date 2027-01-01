// Settings → Connectors, the MCP servers: what one press can connect stands first, then what works, then what is off or
// needs another way. The rows are those behind the plus of a chat; what only Settings says stands under each of them.
import { Plus, RotateCcw } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { AccountLine } from "@/heinzel/places/AccountLine";
import { PlaceRow } from "@/heinzel/places/PlaceRow";
import { found, grouped, isOff, type ToolPlace, useChangePlaces, useToolPlaces } from "@/heinzel/places/places";
import { t } from "@/i18n";
import { useSearchParams } from "@/lib/address";
import { PlaceDetails } from "./PlaceDetails";

/** `?connect=new` opens the field for another address, as the plus of a chat does. */
const CONNECT = "connect";

/** A server that isn't on the list, by its address. */
function Another({ onDone }: { onDone: () => void }) {
  const add = useChangePlaces();
  const [address, setAddress] = useState("");
  const field = useRef<HTMLInputElement>(null);
  const [id, hint] = [useId(), useId()];
  useEffect(() => field.current?.focus(), []);
  const send = (event: FormEvent) => {
    event.preventDefault();
    const typed = address.trim();
    if (!typed) return;
    // People leave the beginning out; hz takes no other.
    const whole = typed.includes("://") ? typed : `https://${typed}`;
    add.mutate({ does: "add-place", address: whole }, { onSuccess: onDone });
  };
  return (
    <form onSubmit={send} className="flex flex-col gap-2 rounded-xl border border-border bg-card p-3">
      <label htmlFor={id} className="text-sm font-medium">
        {t("connectors.address")}
      </label>
      <div className="flex flex-wrap gap-2">
        <input
          ref={field}
          id={id}
          type="text"
          inputMode="url"
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          placeholder="https://"
          aria-describedby={hint}
          aria-invalid={add.isError || undefined}
          value={address}
          onChange={(event) => setAddress(event.target.value)}
          className="h-9 min-w-0 flex-1 basis-60 rounded-lg border border-border bg-input px-2.5 text-sm pointer-coarse:h-11"
        />
        <Button type="submit" className="pointer-coarse:h-11" disabled={add.isPending || !address.trim()}>
          {t(add.isPending ? "connectors.adding" : "connectors.add")}
        </Button>
        <Button type="button" variant="ghost" className="pointer-coarse:h-11" onClick={onDone}>
          {t("places.cancel")}
        </Button>
      </div>
      <p id={hint} role={add.isError ? "alert" : undefined} className="text-xs text-muted-foreground">
        {add.isError ? add.error.message || t("places.failed") : t("connectors.addressHint")}
      </p>
    </form>
  );
}

function Group({ title, children }: { title: string; children: ReactNode[] }) {
  const id = useId();
  if (children.length === 0) return null;
  return (
    <section aria-labelledby={id}>
      <h4 id={id} className="mb-1 text-sm font-medium text-muted-foreground">
        {title}
      </h4>
      <ul className="divide-y divide-border rounded-xl border border-border bg-card px-1">{children}</ul>
    </section>
  );
}

/** It is connected and did not answer the last time. */
const broke = (place: ToolPlace) => place.last_fault !== null;

type Props = {
  /** What the person typed in the page's filter. */
  words: string;
  /** What hz already has of the same service through a plugin, in a sentence; else "". */
  already: (place: ToolPlace) => string;
};

export function McpConnectors({ words, already }: Readonly<Props>) {
  const list = useToolPlaces();
  const back = useChangePlaces();
  const [params, setParams] = useSearchParams();
  const adds = params.get(CONNECT) === "new";
  const setAdds = (on: boolean) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (on) next.set(CONNECT, "new");
        else next.delete(CONNECT);
        return next;
      },
      { replace: true },
    );
  const { data } = list;
  const { usable, open, rest } = grouped(found(data?.places ?? [], words));
  const expired = open.filter(({ state }) => state === "expired");
  const rows = (places: ToolPlace[]) =>
    places.map((place) => (
      <li key={place.place}>
        <PlaceRow place={place} here={data?.here} machine={data?.machine}>
          <PlaceDetails place={place} already={already(place)} />
        </PlaceRow>
      </li>
    ));
  const hidden = words ? [] : (data?.hidden ?? []);
  return (
    <div className="flex flex-col gap-5">
      {list.isError ? (
        <div className="flex items-center gap-2 text-sm">
          <p role="alert" className="flex-1">
            {t("places.unread")}
          </p>
          <Button type="button" disabled={list.isFetching} onClick={() => void list.refetch()}>
            {t("places.again")}
          </Button>
        </div>
      ) : list.isPending ? (
        <p role="status" className="text-sm text-muted-foreground">
          {t("connectors.accountsLoading")}
        </p>
      ) : (
        <>
          {!words && <AccountLine account={data?.account} />}
          <Group title={t("places.attention")}>{rows([...expired, ...usable.filter(broke)])}</Group>
          <Group title={t("places.active")}>{rows(usable.filter((place) => !broke(place)))}</Group>
          <Group title={t("places.could")}>
            {rows(open.filter(({ state }) => state === "sign-in" || state === "in-claude"))}
          </Group>
          <Group title={t("places.off")}>{rows(open.filter(isOff))}</Group>
          <Group title={t("places.otherWay")}>{rows(rest)}</Group>
        </>
      )}
      {adds ? (
        <Another onDone={() => setAdds(false)} />
      ) : (
        <Button type="button" className="self-start pointer-coarse:h-11" onClick={() => setAdds(true)}>
          <Plus aria-hidden />
          {t("connectors.another")}
        </Button>
      )}
      {hidden.length > 0 && (
        <section aria-label={t("connectors.hidden")}>
          <p className="text-xs text-muted-foreground">{t("connectors.hidden")}</p>
          <ul className="mt-1 flex flex-wrap gap-2">
            {hidden.map(({ place, name }) => (
              <li key={place}>
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  className="pointer-coarse:h-11"
                  aria-label={t("connectors.bringBack", { name })}
                  disabled={back.isPending}
                  onClick={() => back.mutate({ does: "show-place", place })}
                >
                  <RotateCcw aria-hidden />
                  {name}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

// What a connector needs from the person that its vendor's page does not ask for: an address and an app password, or a
// key file. The values go once to the connector and are gone from the page as soon as they are sent.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import { api, authorityMiddleware, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";

export type Field = components["schemas"]["ConnectorField"];

const MAX_FILE = 16_384; // what the server takes; a key file has some hundred characters

/** Whether giving these fields is the whole sign-in; when all are optional, the vendor's page follows. */
export const isWholeSignIn = (fields: readonly Field[]) => fields.some((field) => !field.optional);

export function ConnectorFields({
  name,
  title,
  account,
  epoch,
  fields,
  onEntered,
}: Readonly<{
  name: string;
  title: string;
  account: string;
  epoch: number;
  fields: Field[];
  onEntered?: () => void;
}>) {
  const base = useId();
  const client = useQueryClient();
  const [values, setValues] = useState<Record<string, string>>({});
  const [tooLarge, setTooLarge] = useState(false);
  const [round, setRound] = useState(0); // a new round empties a file field, which React can't
  const whole = isWholeSignIn(fields);
  const enter = useMutation({
    mutationFn: (given: Record<string, string>) =>
      unwrap(
        api.POST("/system/connector/enter", {
          body: { name, values: given, ...(account && { account }) },
          middleware: authorityMiddleware(epoch),
        }),
      ),
    gcTime: 0, // the values are not kept for a retry
    onSuccess: () => {
      for (const queryKey of [
        keys.system.connector.accesses,
        keys.system.connector.list,
        keys.system.config.show, // the first and the last account change what serves mail
        ["org", "calendar"],
        ["org", "agenda"],
      ])
        void client.invalidateQueries({ queryKey });
      onEntered?.();
    },
  });
  const value = (field: Field) => values[field.id] ?? field.value ?? "";
  const ready = whole
    ? fields.every((field) => field.optional || value(field).trim())
    : fields.some((field) => value(field).trim());
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!ready || enter.isPending) return;
    enter.mutate(Object.fromEntries(fields.map((field) => [field.id, value(field)])));
    const secrets = new Set(fields.flatMap((field) => (field.secret ? [field.id] : [])));
    setValues((old) => Object.fromEntries(Object.entries(old).filter(([id]) => !secrets.has(id))));
    setRound((old) => old + 1);
  };
  const change = (id: string, next: string) => {
    enter.reset();
    setValues((old) => ({ ...old, [id]: next }));
  };
  const choose = async (id: string, file: File | undefined) => {
    const fits = !file || file.size <= MAX_FILE;
    setTooLarge(!fits);
    change(id, file && fits ? await file.text() : "");
  };
  return (
    <form onSubmit={submit} className="space-y-3">
      {fields.map((field) => {
        const input = `${base}-${field.id}`;
        const hint = field.hint ? `${input}-hint` : undefined;
        return (
          <div key={field.id} className="space-y-1">
            <label htmlFor={input} className="block font-medium">
              {field.title}
              {whole && field.optional && (
                <span className="font-normal text-muted-foreground"> {t("signIn.fieldOptional")}</span>
              )}
            </label>
            {field.hint && (
              <p id={hint} className="text-muted-foreground">
                {field.hint}
              </p>
            )}
            {field.url && (
              <PaneActions>
                <PaneAction icon={ExternalLink} href={field.url}>
                  {t("signIn.fieldPage", { title: field.title })}
                </PaneAction>
              </PaneActions>
            )}
            {field.file ? (
              <input
                key={round}
                id={input}
                type="file"
                accept=".json,application/json,text/plain"
                aria-describedby={hint}
                disabled={enter.isPending}
                onChange={(event) => void choose(field.id, event.target.files?.[0])}
                className="block min-h-11 w-full max-w-sm py-2"
              />
            ) : (
              <input
                id={input}
                type={field.secret ? "password" : "text"}
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                aria-describedby={hint}
                value={value(field)}
                disabled={enter.isPending}
                onChange={(event) => change(field.id, event.target.value)}
                className="h-11 w-full max-w-sm rounded-lg border border-border bg-card px-3"
              />
            )}
          </div>
        );
      })}
      {tooLarge && <p role="alert">{t("signIn.fieldFileTooLarge")}</p>}
      {enter.isError && <p role="alert">{enter.error.message}</p>}
      {enter.data?.message && <p role="status">{enter.data.message}</p>}
      <Button
        type="submit"
        variant={whole ? "default" : "outline"}
        className="min-h-11 min-w-11"
        disabled={!ready || enter.isPending}
      >
        {t(whole ? "signIn.button" : "signIn.fieldUse", { title })}
      </Button>
    </form>
  );
}

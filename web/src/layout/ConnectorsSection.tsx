// Settings → What Heinzels use → Connectors: what connects hz to your tools. First the MCP servers, as behind the plus of a chat;
// then the plugins (they bring adapters for capabilities such as tracker or documents), as cards with what each connects
// and what you use it for; one opens its settings here. Under the cards, which connector serves what (`[capabilities]`).
import { ChevronLeft, Plug } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import type { SchemaSettingInfo } from "@/api/client";
import { useCapabilities, useConnectorReport } from "@/api/queries";
import { CopyCommand } from "@/components/common";
import { Button } from "@/components/ui/button";
import { SearchField } from "@/components/ui/search-field";
import { t } from "@/i18n";
import { isLocalServer } from "@/lib/browser";
import { ViewSlot } from "@/plugins/Views";
import { CalendarWriteGuidance } from "./CalendarWriteGuidance";
import { ConnectorAccounts } from "./ConnectorAccounts";
import { ConnectorRestart } from "./ConnectorRestart";
import { ConnectorSignIn } from "./ConnectorSignIn";
import { type Connector, connectedKinds as connects, WEB_SEARCH } from "./connectorSearch";
import { McpConnectors } from "./McpConnectors";
import { PluginsPending } from "./PluginsPending";
import { SignedInNotice } from "./SignedInNotice";
import { BINDINGS, group, WEB_SEARCH_SETTINGS } from "./settingsSections";
import { WebSearchKey } from "./WebSearchKey";

const ofTheSearch = ({ section, key }: SchemaSettingInfo) => WEB_SEARCH_SETTINGS.includes(`${section}.${key}`);

const DIAGNOSTIC_STATUS = {
  up: "connectors.diagnosticsUp",
  degraded: "connectors.diagnosticsDegraded",
  down: "connectors.diagnosticsDown",
} as const;

const HOST_WORDS = {
  signIn: { how: "connectors.signInHow", here: "connectors.signInTool", host: "connectors.signInHost" },
  setUp: { how: "connectors.setUpHow", here: "connectors.setUpHere", host: "connectors.setUpHost" },
} as const;

/** What hz can't do itself, a sign-in or a setup: its commands, shown when the person asks. They work on the computer
 * hz runs on, so another device only reads them and gets no button that would run them there (61x27). */
function HostCommands({
  what,
  title,
  commands,
}: Readonly<{ what: keyof typeof HOST_WORDS; title: string; commands: string[] }>) {
  const words = HOST_WORDS[what];
  const local = isLocalServer();
  return (
    <details className="mt-1">
      <summary className="cursor-pointer">{t(words.how, { title })}</summary>
      <p className="mt-1 text-muted-foreground">{t(local ? words.here : words.host, { title })}</p>
      <ul className="mt-1 space-y-1">
        {commands.map((command) => (
          <li key={command}>
            {local ? <CopyCommand command={command} /> : <code className="wrap-anywhere">{command}</code>}
          </li>
        ))}
      </ul>
    </details>
  );
}

/** The data people know by one word; what a plugin connects beyond that is said on its card. */
const DATA = {
  mail: "connectors.data.mail",
  calendar: "connectors.data.calendar",
  documents: "connectors.data.documents",
  tracker: "connectors.data.tracker",
  chat: "connectors.data.chat",
  meetings: "connectors.data.meetings",
  "code-host": "connectors.data.code",
} as const;

/** What a plugin in use already brings of the service `name`: that service itself, or the same kind of data. */
export function alreadyBrings(name: string, plugins: readonly { title: string; kinds: readonly string[] }[]): string {
  const called = name.toLowerCase();
  for (const { title, kinds } of plugins) {
    const known = kinds.filter((kind): kind is keyof typeof DATA => kind in DATA);
    const same = called.includes(title.toLowerCase()) || known.some((kind) => called.includes(kind));
    if (same && known.length > 0)
      return t("connectors.already", { plugin: title, what: listed(known.map((kind) => t(DATA[kind]))) });
  }
  return "";
}

/** "mail, calendar and documents". */
const listed = (words: string[]) =>
  words.length < 2
    ? words.join("")
    : t("connectors.and", { first: words.slice(0, -1).join(", "), last: words.at(-1) ?? "" });

type Props = {
  connectors: Connector[];
  workspace?: string;
  /** The installed plugins are still loading: say so, never "no connector installed". */
  loading?: boolean;
  open: Connector | undefined;
  settings: SchemaSettingInfo[];
  /** What its own search is about from the first look on. */
  find?: string;
  onOpen: (id: string) => void;
  renderSettings: (settings: SchemaSettingInfo[], heading: string) => ReactNode;
};

export function ConnectorsSection({
  connectors,
  workspace,
  loading = false,
  open,
  settings,
  find = "",
  onOpen,
  renderSettings,
}: Props) {
  const capabilities = useCapabilities();
  const report = useConnectorReport(open !== undefined);
  const [diagnosticsOpen, setDiagnosticsOpen] = useState(false);
  const [words, setWords] = useState(find);
  const through = useId();
  /** The capabilities bound to one of `connector`'s adapters, or served by one that a module's own setting names. */
  const used = (connector: Connector) => {
    const adapters = new Set((connector.plugin.capabilities ?? []).map((capability) => capability.split(":")[0]));
    const chosen = new Set(
      (capabilities.data?.uses ?? [])
        .filter((use) => use.setting && use.adapter && adapters.has(use.adapter))
        .map((use) => use.capability),
    );
    return (capabilities.data?.capabilities ?? [])
      .filter(
        (capability) =>
          chosen.has(capability.name) ||
          (capability.adapters?.length ? capability.adapters : capability.bound ? [capability.bound] : []).some(
            (adapter) => adapters.has(adapter),
          ),
      )
      .map((capability) => capability.name);
  };
  if (open) {
    const searches = connects(open).includes(WEB_SEARCH);
    const own = settings.filter(
      (setting) => open.groups.includes(group(setting.section)) || (searches && ofTheSearch(setting)),
    );
    const bound = used(open);
    const providers = (report.data?.connectors ?? []).filter(
      (provider) => provider.distribution === open.plugin.distribution,
    );
    // A connector says nothing about a sign-in when its tool has none, as with Issues: then it is only set up.
    const signIns = providers.filter((provider) => provider.sign_in || provider.login);
    const setUps = providers.filter((provider) => !signIns.includes(provider) && provider.connect.length > 0);
    return (
      <>
        <PluginsPending inline />
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={() => onOpen("connectors")}
          className="mb-3 -ml-2.5 text-muted-foreground"
        >
          <ChevronLeft aria-hidden />
          {t("connectors.title")}
        </Button>
        <p className="mb-1 text-sm text-muted-foreground">{open.plugin.summary}</p>
        <p className="mb-4 text-sm text-muted-foreground">
          {t("connectors.connects", {
            what: connects(open).join(", "),
          })}
          {" · "}
          {bound.length ? t("connectors.usedFor", { what: bound.join(", ") }) : t("connectors.unused")}
        </p>
        {searches && <WebSearchKey />}
        {[...new Set(open.plugin.modules)].map((module) => (
          <ViewSlot key={module} slot="settings" section={module} setup />
        ))}
        {!searches && (providers.length === 0 || signIns.length > 0) && (
          <section className="mb-4 space-y-2 rounded-xl border border-border bg-card p-3 text-sm">
            <h3 className="font-medium">{t("connectors.signIn")}</h3>
            <p className="text-muted-foreground">{t("settings.scope.connectorAccount")}</p>
            {providers.length === 0 ? (
              <p className="text-muted-foreground">
                {t(report.isPending ? "connectors.signInLoading" : "connectors.signInUnknown")}
              </p>
            ) : (
              <ul className="space-y-2">
                {signIns.map(({ name, title, login, sign_in, connect }) => (
                  <li key={name}>
                    {providers.length > 1 && <p className="font-medium">{title}</p>}
                    <p>
                      {t(
                        login?.signed_in === true
                          ? "connectors.signInStored"
                          : login?.signed_in === false
                            ? "connectors.signInMissing"
                            : "connectors.signInUnknown",
                      )}
                    </p>
                    {login?.account && <p className="text-muted-foreground">{login.account}</p>}
                    {sign_in && <ConnectorSignIn name={name} title={title} />}
                    {sign_in && <ConnectorAccounts name={name} title={title} />}
                    {!sign_in && login?.signed_in !== true && connect.length > 0 && (
                      <HostCommands what="signIn" title={title} commands={connect} />
                    )}
                  </li>
                ))}
              </ul>
            )}
            <ConnectorRestart
              title={open.title}
              serves={open.plugin.capabilities ?? []}
              settings={settings}
              workspace={workspace}
            />
          </section>
        )}
        {setUps.length > 0 && (
          <section className="mb-4 space-y-2 rounded-xl border border-border bg-card p-3 text-sm">
            <h3 className="font-medium">{t("connectors.setUp")}</h3>
            {setUps.map(({ name, title, connect }) => (
              <HostCommands key={name} what="setUp" title={title} commands={connect} />
            ))}
          </section>
        )}
        <details
          className="mb-4 rounded-xl border border-border bg-card p-3 text-sm"
          onToggle={(event) => setDiagnosticsOpen(event.currentTarget.open)}
        >
          <summary className="cursor-pointer font-medium">{t("connectors.diagnostics")}</summary>
          <p className="mt-2 text-muted-foreground">{t("connectors.diagnosticsHint")}</p>
          {providers.flatMap((provider) => provider.checks).length === 0 ? (
            <p className="mt-2 text-muted-foreground">{t("connectors.diagnosticsNone")}</p>
          ) : (
            <ul className="mt-2 space-y-2">
              {providers.flatMap((provider) =>
                provider.checks.map((check) => (
                  <li key={`${provider.name}:${check.name}`}>
                    <p>
                      <span className="font-medium">{check.name}</span>
                      {" · "}
                      <span>{t(DIAGNOSTIC_STATUS[check.status])}</span>
                    </p>
                    {check.detail && <p className="text-muted-foreground">{check.detail}</p>}
                    {check.fix && (
                      <p className="text-muted-foreground">{t("connectors.diagnosticsFix", { fix: check.fix })}</p>
                    )}
                  </li>
                )),
              )}
            </ul>
          )}
          {diagnosticsOpen &&
            [...new Set(open.plugin.modules)].map((module) => (
              <ViewSlot key={module} slot="settings" section={module} setup={false} />
            ))}
        </details>
        {own.length ? (
          renderSettings(own, open.title)
        ) : (
          <>
            <h3 className="mb-2 text-ui font-medium">{open.title}</h3>
            <p className="text-sm text-muted-foreground">{t("connectors.noSettings")}</p>
          </>
        )}
      </>
    );
  }
  const bindings = settings.filter((setting) => group(setting.section) === BINDINGS);
  // Also without a search service: the search of a Heinzel's own AI goes by the same switch.
  const searching = settings.filter(ofTheSearch);
  const inUse = connectors
    .filter(({ plugin }) => plugin.enabled)
    .map((connector) => ({ title: connector.title, kinds: used(connector) }))
    .filter(({ kinds }) => kinds.length > 0);
  const wanted = words.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = connectors.filter((connector) => {
    const text = `${connector.title} ${connector.plugin.summary} ${connects(connector).join(" ")} plugin`.toLowerCase();
    return wanted.every((word) => text.includes(word));
  });
  return (
    <>
      <PluginsPending inline />
      <SignedInNotice />
      <h3 className="mb-1 text-ui font-medium max-sm:sr-only">{t("connectors.title")}</h3>
      <p className="mb-4 text-sm text-muted-foreground">{t("connectors.intro")}</p>
      <SearchField
        label={t("connectors.filter")}
        placeholder={t("connectors.filter")}
        className="mb-5 border border-border"
        value={words}
        onChange={(event) => setWords(event.target.value)}
      />
      <McpConnectors words={words} already={(place) => alreadyBrings(place.name, inUse)} />
      <section aria-labelledby={through} className="mt-8">
        <h4 id={through} className="mb-1 text-ui font-medium">
          {t("connectors.plugins")}
        </h4>
        {connectors.length > 0 && <CalendarWriteGuidance connectors={connectors} onOpen={onOpen} />}
        <p className="mb-3 text-sm text-muted-foreground">{t("connectors.pluginsIntro")}</p>
        {connectors.length === 0 ? (
          <p role={loading ? "status" : undefined} className="text-sm text-muted-foreground">
            {t(loading ? "connectors.loading" : "connectors.none")}
          </p>
        ) : (
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(15rem,1fr))] gap-3">
            {shown.map((connector) => {
              const bound = used(connector);
              return (
                <li key={connector.id}>
                  <button
                    type="button"
                    onClick={() => onOpen(connector.id)}
                    className="flex h-full w-full flex-col gap-1.5 rounded-xl border border-border bg-card p-3 text-left transition-colors hover:bg-accent/40"
                  >
                    <span className="flex items-center gap-2">
                      <Plug aria-hidden className="size-(--icon) shrink-0 text-icon" />
                      <span className="min-w-0 text-ui font-medium [overflow-wrap:anywhere]">{connector.title}</span>
                      {!connector.plugin.enabled && (
                        <span className="ml-auto shrink-0 text-ui-sm text-muted-foreground">
                          {t("plugins.disabled")}
                        </span>
                      )}
                    </span>
                    <span className="line-clamp-2 text-ui-sm text-muted-foreground">{connector.plugin.summary}</span>
                    <span className="mt-auto text-ui-sm">
                      {t("connectors.connects", {
                        what: connects(connector).join(", "),
                      })}
                    </span>
                    <span className={bound.length ? "text-ui-sm text-ok" : "text-ui-sm text-muted-foreground"}>
                      {bound.length
                        ? t("connectors.usedFor", {
                            what: bound.join(", "),
                          })
                        : t("connectors.unused")}
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        )}
        {bindings.length > 0 && !words && (
          <div className="mt-8">{renderSettings(bindings, t("connectors.bindings"))}</div>
        )}
        {searching.length > 0 && !words && (
          <div className="mt-8">{renderSettings(searching, t("settings.found.webSearch"))}</div>
        )}
      </section>
    </>
  );
}

// A folder on a question (ADR 0224): what a yes to it means, in the words hz itself says at a terminal (`agreed_to`), and
// that the person's Mac asks them itself after the press (ADR 0199), because a press alone can come from any program.
import {
  Copy,
  FileCode,
  Fingerprint,
  Globe,
  Hand,
  Hourglass,
  KeyRound,
  ListChecks,
  Lock,
  LockOpen,
} from "lucide-react";
import { t } from "@/i18n";
import { Fact } from "./Facts";
import type { Access, HeinzelAsk, May } from "./types";
import { seen } from "./words";

type InFolder = Extract<May, { kind: "folder" }>;

export const folderIn = (access: Access | null | undefined): InFolder | undefined =>
  access?.may.find((one): one is InFolder => one.kind === "folder");

/** Where git signs in after a yes, each server by its name: the yes covers these and no other. */
function online(servers: HeinzelAsk["servers"] | undefined): string {
  if (!servers) return t("jobs.folder.online"); // an hz that does not tell them
  const names = new Set(Object.values(servers).flatMap((some) => some.map((one) => seen(one.replace(/^.*@/, "")))));
  return names.size > 0 ? t("jobs.folder.servers", { servers: [...names].join(", ") }) : t("jobs.folder.noServer");
}

type FolderProps = {
  access: Access;
  servers: HeinzelAsk["servers"] | undefined;
  /** The titles of the jobs that would work there, where the card does not show them anyway. */
  jobs?: readonly string[];
};

/** What stands under the folder itself; nothing for a question about data. */
export function FolderFacts({ access, servers, jobs = [] }: FolderProps) {
  const folder = folderIn(access);
  if (!folder) return null;
  return (
    <>
      {jobs.length > 0 && (
        <Fact icon={ListChecks}>
          {t("jobs.folder.jobs", { jobs: jobs.map((title) => `“${seen(title)}”`).join(", ") })}
        </Fact>
      )}
      {folder.rehearsal ? (
        <>
          <Fact icon={Copy}>{t("jobs.folder.copy")}</Fact>
          <Fact icon={Lock}>{t("jobs.folder.stays")}</Fact>
        </>
      ) : (
        <>
          <Fact icon={KeyRound}>{t("jobs.folder.reaches")}</Fact>
          <Fact icon={Globe}>{online(servers)}</Fact>
          <Fact icon={LockOpen}>{t("jobs.folder.password")}</Fact>
          <Fact icon={Lock}>{t("jobs.folder.closed")}</Fact>
          <Fact icon={Hand}>{t("jobs.folder.leaves")}</Fact>
          <Fact icon={FileCode}>{t("jobs.folder.later")}</Fact>
        </>
      )}
      <Fact icon={Hourglass}>{t("jobs.folder.nobody")}</Fact>
      <Fact icon={Fingerprint}>{t("jobs.folder.asks")}</Fact>
    </>
  );
}

/** Said while the press waits for the person at their Mac: up to a minute, and nothing on the card moves. */
export const AsksYou = ({ ask, pressed }: { ask: HeinzelAsk; pressed: boolean }) =>
  (folderIn(ask.access) || folderIn(ask.heinzel?.access)) && (
    <p role="status" className="pt-2 font-medium empty:hidden">
      {pressed ? t("jobs.folder.now") : ""}
    </p>
  );

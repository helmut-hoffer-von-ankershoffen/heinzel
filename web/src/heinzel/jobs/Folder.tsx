// A folder on a question (ADR 0224): what a yes to it means, in the words hz itself says at a terminal (`agreed_to`), and
// that the person's Mac asks them itself after the press (ADR 0199), because a press alone can come from any program.
import { Copy, FileCode, Fingerprint, Globe, Hand, Hourglass, KeyRound, Lock, LockOpen } from "lucide-react";
import { t } from "@/i18n";
import { Fact } from "./Facts";
import type { Access, HeinzelAsk, May } from "./types";

type InFolder = Extract<May, { kind: "folder" }>;

export const folderIn = (access: Access | null | undefined): InFolder | undefined =>
  access?.may.find((one): one is InFolder => one.kind === "folder");

/** What stands under the folder itself; nothing for a question about data. */
export function FolderFacts({ access }: { access: Access }) {
  const folder = folderIn(access);
  if (!folder) return null;
  return (
    <>
      {folder.rehearsal ? (
        <>
          <Fact icon={Copy}>{t("jobs.folder.copy")}</Fact>
          <Fact icon={Lock}>{t("jobs.folder.stays")}</Fact>
        </>
      ) : (
        <>
          <Fact icon={KeyRound}>{t("jobs.folder.reaches")}</Fact>
          <Fact icon={Globe}>{t("jobs.folder.online")}</Fact>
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

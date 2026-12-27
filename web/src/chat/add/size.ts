import { t } from "@/i18n";
import type { Thing } from "./types";

export function sizeOf(bytes: number): string {
  if (bytes < 1_000_000) return t("add.size.kb", { size: Math.max(1, Math.round(bytes / 1000)) });
  const size = bytes / 1_000_000;
  return t("add.size.mb", { size: size < 10 ? size.toFixed(1) : Math.round(size) });
}

/** What stands under the name: a folder's files, else how big it is and how many pages it has. */
export function about(thing: Pick<Thing, "kind" | "bytes" | "files" | "pages" | "change">): string {
  if (thing.kind === "folder") {
    const files =
      thing.files === 1
        ? t("add.folderFile")
        : t("add.folderFiles", { count: (thing.files ?? 0).toLocaleString("en") });
    return `${files}, ${t(thing.change ? "add.folderChange" : "add.folderLook")}`;
  }
  const pages = !thing.pages ? "" : thing.pages === 1 ? t("add.page") : t("add.pages", { count: thing.pages });
  return [pages, sizeOf(thing.bytes)].filter(Boolean).join(", ");
}

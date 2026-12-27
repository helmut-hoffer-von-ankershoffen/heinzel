// A skill from somewhere else, such as one of Claude's (ADR 0237): choose its folder or a file, read all of it, and then
// one press for exactly that text. Nothing of it is here before.
import { File as FileIcon, Folder } from "lucide-react";
import { useId, useRef, useState } from "react";
import { StableInput } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { t } from "@/i18n";
import { isIOS } from "@/lib/browser";
import { type Found, type Skill, useBringIn } from "./queries";
import { SkillText } from "./SkillText";

/** As many files as a skill may have, and as much as they may hold, with room for what hz leaves out. */
const MAX_FILES = 100;
const MAX_BYTES = 4_000_000;

/** The files a person chose, by their path, as text; null when they are too much for a skill. */
async function chosen(list: FileList): Promise<Record<string, string> | null> {
  const files = [...list].filter(
    (file) =>
      !pathOf(file)
        .split("/")
        .some((part) => part.startsWith(".")),
  );
  if (files.length > MAX_FILES || files.reduce((sum, { size }) => sum + size, 0) > MAX_BYTES) return null;
  return Object.fromEntries(await Promise.all(files.map(async (file) => [pathOf(file), await file.text()])));
}

const pathOf = (file: File): string => file.webkitRelativePath || file.name;

export function BringIn({ onCame, onCancel }: { onCame: (name: string) => void; onCancel: () => void }) {
  const id = useId();
  const bring = useBringIn();
  const folder = useRef<HTMLInputElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const [place, setPlace] = useState("");
  const [found, setFound] = useState<{ from: Found; skill: Skill } | null>(null);
  const [name, setName] = useState("");
  const [tooBig, setTooBig] = useState(false);
  const look = (from: Found) =>
    bring.mutate(from, {
      onSuccess: (skill) => {
        setFound({ from, skill });
        setName(skill.title);
      },
    });
  const take = async (list: FileList | null) => {
    if (!list?.length) return;
    const files = await chosen(list);
    setTooBig(files === null);
    if (files) look({ files });
  };
  if (found)
    return (
      <section
        aria-labelledby={id}
        className="flex min-w-0 max-w-2xl flex-col gap-4 rounded-lg border border-border bg-card p-4 text-sm"
      >
        <h2 id={id} className="font-semibold">
          {found.skill.title}
        </h2>
        <p className="border-l-2 border-warn pl-3">{t("skills.bring.read")}</p>
        <SkillText skill={found.skill} />
        <label htmlFor={`${id}n`} className="flex flex-col gap-1 text-xs font-medium text-muted-foreground">
          {t("skills.bring.as")}
          <StableInput
            id={`${id}n`}
            value={name}
            maxLength={64}
            onValue={setName}
            className="min-h-11 rounded-lg border border-border bg-input px-3 py-2 text-sm font-normal text-foreground"
          />
        </label>
        {bring.isError && <p role="alert">{reasonOf(bring.error)}</p>}
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="solid"
            disabled={bring.isPending || !name.trim()}
            onClick={() =>
              bring.mutate(
                { ...found.from, name, seen: found.skill.print },
                { onSuccess: (skill) => onCame(skill.name) },
              )
            }
          >
            {t("skills.bring.yes")}
          </Button>
          <Button type="button" onClick={onCancel}>
            {t("skills.cancel")}
          </Button>
        </div>
      </section>
    );
  return (
    <section aria-labelledby={id} className="flex max-w-2xl flex-col gap-3 text-sm">
      <h2 id={id} className="font-semibold">
        {t("skills.bring.title")}
      </h2>
      <p className="text-muted-foreground">{t("skills.bring.help")}</p>
      <div className="flex flex-wrap gap-2">
        {/* WebKit before iOS 18.4 knows no folder field: it opens its menu with the camera, which ends our app there. */}
        {!isIOS() && (
          <Button type="button" disabled={bring.isPending} onClick={() => folder.current?.click()}>
            <Folder aria-hidden />
            {t("skills.bring.folder")}
          </Button>
        )}
        <Button type="button" disabled={bring.isPending} onClick={() => file.current?.click()}>
          <FileIcon aria-hidden />
          {t("skills.bring.file")}
        </Button>
        <input
          ref={folder}
          type="file"
          hidden
          aria-label={t("skills.bring.folder")}
          // React knows no `webkitdirectory`; every browser of ours does.
          {...{ webkitdirectory: "" }}
          onChange={(event) => void take(event.target.files)}
        />
        <input
          ref={file}
          type="file"
          hidden
          accept=".md,text/markdown"
          aria-label={t("skills.bring.file")}
          onChange={(event) => void take(event.target.files)}
        />
      </div>
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (place.trim()) look({ place });
        }}
      >
        <label
          htmlFor={`${id}p`}
          className="flex min-w-0 flex-1 basis-60 flex-col gap-1 text-xs font-medium text-muted-foreground"
        >
          {t("skills.bring.place")}
          <StableInput
            id={`${id}p`}
            value={place}
            maxLength={1000}
            onValue={setPlace}
            className="min-h-11 rounded-lg border border-border bg-input px-3 py-2 text-sm font-normal text-foreground"
          />
        </label>
        <Button type="submit" className="min-h-11" disabled={!place.trim() || bring.isPending}>
          {t("skills.bring.look")}
        </Button>
      </form>
      {tooBig && <p role="alert">{t("skills.bring.tooBig")}</p>}
      {bring.isError && <p role="alert">{reasonOf(bring.error)}</p>}
      <Button type="button" className="self-start" onClick={onCancel}>
        {t("skills.cancel")}
      </Button>
    </section>
  );
}

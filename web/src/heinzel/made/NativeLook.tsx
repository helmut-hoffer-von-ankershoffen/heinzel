// How a widget looks on the person's iPhone, iPad and Mac, and the press that puts it there (ADR 0249). The press counts
// for the very design that stands here; every address a press on the widget opens is written out.
import { Maximize2, Minimize2, Smartphone } from "lucide-react";
import { useState } from "react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { type Face, NativeFace, ROOMS } from "./NativeFace";
import { isNode, type Node, nodes, text } from "./nativeTree";
import { type Made, useDevicePreview, usePutOnDevices } from "./queries";

const FIRST: ReadonlySet<Face> = new Set(["small", "medium"]);

/** What stands on a face, for people who listen. */
function wordsOf(node: Node): string[] {
  if (text(node.say)) return [text(node.say)];
  const own = [text(node.words), typeof node.value === "number" ? `${node.value} ${text(node.unit)}`.trim() : ""];
  return [...own, ...nodes(node.parts).flatMap(wordsOf), ...nodes(node.rows).flatMap(wordsOf)].filter(Boolean);
}

const heardOf = (face: Node) => (isNode(face.root) ? wordsOf(face.root).join(", ") : "");

/** One face of a widget that is only made for the devices, where it stands on Today, too. */
export function NativeAlone({ made }: { made: Made }) {
  const { data } = useDevicePreview(made);
  const size = made.artifact.size === "small" ? "small" : "medium";
  const face = data?.card.faces[size];
  return (
    <>
      <h3 className="min-h-7 pr-10 text-xs text-muted-foreground wrap-anywhere">{made.artifact.title}</h3>
      {isNode(face) && (
        <div className="overflow-x-auto">
          <NativeFace size={size} face={face} pictures={data?.pictures} label={heardOf(face)} />
        </div>
      )}
    </>
  );
}

export function NativeLook({ made }: { made: Made }) {
  const { data } = useDevicePreview(made);
  const put = usePutOnDevices(made);
  const [all, setAll] = useState(false);
  if (!data) return null;
  const { card, addresses, design, note, on_devices: there, pictures } = data;
  const faces = (Object.keys(ROOMS) as Face[]).flatMap((size) => {
    const face = card.faces[size];
    return isNode(face) ? [{ size, face }] : [];
  });
  const shown = all ? faces : faces.filter(({ size }) => FIRST.has(size));
  return (
    <>
      <p className="text-xs text-muted-foreground">{t(there ? "made.onDevices" : "made.likeThis")}</p>
      {/* biome-ignore lint/a11y/noNoninteractiveTabindex: what is wider than the chat is moved with the keys, too */}
      <ul tabIndex={0} aria-label={t("made.onDevices")} className="flex gap-3 overflow-x-auto pb-1">
        {shown.map(({ size, face }) => (
          <li key={size} className="flex shrink-0 flex-col gap-1 text-xs text-muted-foreground">
            <NativeFace size={size} face={face} pictures={pictures} label={heardOf(face)} />
            {t(`made.size.${size}`)}
          </li>
        ))}
      </ul>
      {addresses && addresses.length > 0 && (
        <div className="text-xs wrap-anywhere">
          {t("made.opens")}
          {addresses.map((each) => (
            <p key={each} className="font-mono">
              {each}
            </p>
          ))}
        </div>
      )}
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
      {put.error && (
        <p role="alert" className="text-xs wrap-anywhere">
          {put.error.message}
        </p>
      )}
      <PaneActions>
        <PaneAction icon={Smartphone} disabled={put.isPending} onClick={() => put.mutate({ design, on: !there })}>
          {t(there ? "made.offDevices" : "made.toDevices")}
        </PaneAction>
        {faces.length > shown.length || all ? (
          <PaneAction icon={all ? Minimize2 : Maximize2} aria-expanded={all} onClick={() => setAll(!all)}>
            {t(all ? "made.fewSizes" : "made.allSizes")}
          </PaneAction>
        ) : null}
      </PaneActions>
    </>
  );
}

// One picture of an answer, large, with everything its site says about it.
import type { RefObject } from "react";
import type { components } from "@/api/schema";
import { Sheet } from "../add/Sheet";
import { From } from "./Picture";
import { sourceOf } from "./reference";

export default function LargePicture({
  picture,
  words,
  opener,
  onClose,
}: {
  picture: components["schemas"]["PictureView"];
  words: string;
  opener: RefObject<HTMLElement | null>;
  onClose: () => void;
}) {
  const from = sourceOf(picture.source);
  const by = [picture.by, picture.licence].filter(Boolean).join(", ");
  return (
    <Sheet title={words} opener={opener} wide onClose={onClose}>
      <div className="grid min-h-40 min-w-0 flex-1 place-items-center overflow-auto rounded-lg">
        <img
          src={`data:image/jpeg;base64,${picture.picture}`}
          alt={words}
          width={picture.width}
          height={picture.height}
          className="h-auto max-h-[calc(var(--hz-viewport-height,100dvh)-12rem)] w-auto max-w-full rounded-lg object-contain"
        />
      </div>
      <p className="shrink-0 text-xs text-muted-foreground [overflow-wrap:anywhere]">
        {picture.words && <span className="block">{picture.words}</span>}
        {from && <From source={from} />}
        {by && `, ${by}`}
      </p>
    </Sheet>
  );
}

// The picture with what the person draws on it: a pen for marks, a brush that blacks out, undo. Drawing needs a
// pointer; the picture is an extra, so everything else in the sheet works without one.
import { Brush, ImageOff, Pencil, Undo2 } from "lucide-react";
import { type PointerEvent, useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import { drawMarks, type Mark, type Spot, widthAt } from "./marks";
import type { Picture } from "./store";

export function Markup({
  picture,
  name,
  marks,
  onMarks,
  onRemove,
}: Readonly<{
  picture: Picture;
  name: string;
  marks: Mark[];
  onMarks: (marks: Mark[]) => void;
  onRemove: () => void;
}>) {
  const [tool, setTool] = useState<Mark["tool"]>("pen");
  const [drawing, setDrawing] = useState<Mark | null>(null);
  // Every spot of the stroke so far. React draws the moves a little later, so on a busy machine `drawing` ends before
  // the finger did, and what lay under the end of a brush stroke would be sent uncovered.
  const stroke = useRef<Mark | null>(null);
  const draw = (mark: Mark | null) => {
    stroke.current = mark;
    setDrawing(mark);
  };
  const [image, setImage] = useState<HTMLImageElement | null>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [shown, setShown] = useState(0);
  useEffect(() => {
    const loaded = new Image();
    loaded.onload = () => setImage(loaded);
    loaded.src = picture.url;
    return () => {
      loaded.onload = null;
    };
  }, [picture.url]);
  useLayoutEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const measure = () => setShown(element.getBoundingClientRect().width);
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(element);
    return () => observer?.disconnect();
  }, []);
  const zoom = shown ? shown / picture.width : 1;
  useLayoutEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!canvas.current || !context || !image) return;
    canvas.current.width = image.naturalWidth;
    canvas.current.height = image.naturalHeight;
    const scale = image.naturalWidth / picture.width;
    context.setTransform(scale, 0, 0, scale, 0, 0);
    context.drawImage(image, 0, 0, picture.width, picture.height);
    drawMarks(context, drawing ? [...marks, drawing] : marks);
  }, [image, marks, drawing, picture]);
  const spot = useCallback(
    (event: PointerEvent): Spot => {
      const box = event.currentTarget.getBoundingClientRect();
      const across = ((event.clientX - box.left) / box.width) * picture.width;
      const down = ((event.clientY - box.top) / box.height) * picture.height;
      return [Math.round(across * 10) / 10, Math.round(down * 10) / 10];
    },
    [picture.width, picture.height],
  );
  const tools = [
    { value: "pen", label: t("point.pen"), icon: Pencil },
    { value: "brush", label: t("point.brush"), icon: Brush },
  ] as const;
  const toolsId = useId();
  return (
    <figure className="min-w-0">
      <div className="flex justify-center overflow-hidden rounded-lg border border-border bg-muted">
        <canvas
          ref={canvas}
          role="img"
          aria-label={t("point.picture", { name })}
          width={picture.width}
          height={picture.height}
          className="block max-h-[min(20rem,calc(var(--hz-viewport-height,100dvh)*0.38))] max-w-full cursor-crosshair touch-none"
          style={{ aspectRatio: `${picture.width} / ${picture.height}` }}
          onPointerDown={(event) => {
            if (event.button !== 0) return;
            event.currentTarget.setPointerCapture(event.pointerId);
            draw({ tool, width: widthAt(tool, zoom), spots: [spot(event)] });
          }}
          onPointerMove={(event) => {
            const now = stroke.current;
            if (now) draw({ ...now, spots: [...now.spots, spot(event)] });
          }}
          onPointerUp={(event) => {
            const now = stroke.current;
            if (now) onMarks([...marks, { ...now, spots: [...now.spots, spot(event)] }]);
            draw(null);
          }}
          onPointerCancel={() => draw(null)}
        />
      </div>
      <figcaption id={toolsId} className="mt-2 mb-1 text-sm text-muted-foreground">
        {t("point.tools")}
      </figcaption>
      <div className="flex items-center gap-1">
        <div className="w-44">
          <SegmentedControl
            labelledBy={toolsId}
            legend={t("point.tools")}
            segments={tools}
            value={tool}
            selectOnArrow
            onSelect={setTool}
          />
        </div>
        <Button
          variant="ghost"
          size="sm"
          className="pointer-coarse:h-11"
          disabled={marks.length === 0}
          onClick={() => onMarks(marks.slice(0, -1))}
        >
          <Undo2 aria-hidden />
          {t("point.undo")}
        </Button>
        <Button
          variant="ghost"
          size="icon"
          className="ml-auto size-8 pointer-coarse:size-11"
          aria-label={t("point.picture.remove")}
          title={t("point.picture.remove")}
          onClick={onRemove}
        >
          <ImageOff aria-hidden />
        </Button>
      </div>
    </figure>
  );
}

/** The picture as it is sent: the marks are part of its pixels. */
export async function withMarks(picture: Picture, marks: readonly Mark[], pack: (canvas: HTMLCanvasElement) => string) {
  if (!marks.length) return picture.url;
  const image = new Image();
  image.src = picture.url;
  await image.decode();
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight;
  const context = canvas.getContext("2d");
  if (!context) throw new Error("No canvas.");
  const scale = image.naturalWidth / picture.width;
  context.setTransform(scale, 0, 0, scale, 0, 0);
  context.drawImage(image, 0, 0, picture.width, picture.height);
  drawMarks(context, marks);
  return pack(canvas);
}

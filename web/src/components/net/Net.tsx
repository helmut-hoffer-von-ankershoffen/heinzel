// A net of dots and lines: notes and their links, Heinzels and what they say to each other. A press on a dot or beside it
// opens it, the arrow keys go from dot to dot. It never moves by itself, and a list beside it always holds the same.
import {
  ControlButton,
  Controls,
  type Edge,
  Handle,
  type Node,
  type NodeProps,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  useViewport,
  type Viewport,
} from "@xyflow/react";
import { Maximize } from "lucide-react";
import {
  createContext,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
  use,
  useLayoutEffect,
  useMemo,
  useState,
} from "react";
import { usePageSwipes } from "@/components/graph/GraphCanvas";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { between, filling, nextSpot, SIDE, type Spot, spots, through, viewOf } from "./layout";

export type NetDot = {
  id: string;
  title: string;
  /** What is read aloud, if it says more than the title. */
  label?: string;
  /** How wide it is on the screen, in pixels. */
  size: number;
  /** What gets its name first when there is no room for all of them. */
  weight: number;
  /** Not lit: it stands back, because something else was chosen. */
  lit?: boolean;
  /** It can't be opened: drawn as an outline, and passed by. */
  hollow?: boolean;
  /** What is drawn instead of a plain dot: the hat of a Heinzel, the sign of a topic. */
  drawing?: ReactNode;
};
export type NetLine = {
  source: string;
  target: string;
  title?: string;
  width?: number;
  dashed?: boolean;
  chosen?: boolean;
};
type DotData = { one: NetDot };
type DotNode = Node<DotData, "dot">;
type Side = "below" | "above" | "right" | "left";
/** Where a name stands, and how far it is moved sideways to stay inside the box. */
type Place = { side: Side; aside: number; text: string };
type Shared = {
  crowd: number;
  named: ReadonlyMap<string, Place>;
  focused: string;
  open: (id: string) => void;
  go: (from: string, key: string) => boolean;
  focus: (id: string) => void;
};
const NetContext = createContext<Shared | null>(null);

/** A press this close to a dot, in pixels of the screen, is meant for it: a finger is wider than a dot. */
const NEAR = 28;
/** So close to its end a press on a line is meant for the dot there, but never on more than a third of the line. */
const END = 22;
/** So many stand well in a low box; what belongs to the picture is then in sight below it. */
const FEW = 12;
const LETTER = 6.6;
const HEIGHT = 18;
/** So many letters a name has at most, and fewer where all of them would be cut off by the edge. */
const LENGTHS = [26, 14, 9];
const short = (title: string, most: number) => (title.length > most ? `${title.slice(0, most - 1).trimEnd()}…` : title);

/** A name cut off by the edge is worse than any line through it. */
const CUT = 1000;

/** Which names have room at this zoom, the weightiest first, and what is lit before all others. */
function namedAt(
  dots: readonly NetDot[],
  lines: readonly NetLine[],
  at: ReadonlyMap<string, Spot>,
  zoom: number,
  part: number,
): Map<string, Place> {
  const taken: [number, number, number, number][] = [];
  const near = new Map<string, Spot[]>();
  for (const { source, target } of lines)
    for (const [one, other] of [
      [source, target],
      [target, source],
    ] as const) {
      const spot = at.get(other);
      if (spot) near.set(one, [...(near.get(one) ?? []), { x: spot.x * zoom, y: spot.y * zoom }]);
    }
  const named = new Map<string, Place>();
  // No name stands on a dot, its own or another one.
  for (const { id, size } of dots) {
    const spot = at.get(id);
    const [x, y, half] = [(spot?.x ?? 0) * zoom, (spot?.y ?? 0) * zoom, (size * part) / 2 - 1];
    taken.push([x - half, y - half, x + half, y + half]);
  }
  const across = [...at.values()].map(({ x }) => x * zoom);
  const [first, last] = [Math.min(...across) - SIDE + 4, Math.max(...across) + SIDE - 4];
  const order = [...dots].sort((a, b) => Number(b.lit !== false) - Number(a.lit !== false) || b.weight - a.weight);
  for (const one of order) {
    const spot = at.get(one.id);
    if (!spot) continue;
    const [x, y, far] = [spot.x * zoom, spot.y * zoom, (one.size * part) / 2 + 2];
    let least = Number.POSITIVE_INFINITY;
    let best: [Place, [number, number, number, number]] | null = null;
    for (const most of LENGTHS) {
      if (least < CUT) break;
      const text = short(one.title, most);
      const wide = text.length * LETTER + 6;
      const inside = Math.max(first, Math.min(last - wide, x - wide / 2));
      const aside = inside - (x - wide / 2);
      // Below it, or wherever else beside it there is room and fewer of its own lines run through the name.
      const places: [Side, number, number, number][] = [
        ["below", inside, y + far, aside],
        ["above", inside, y - far - HEIGHT, aside],
        ["right", x + far, y - HEIGHT / 2, 0],
        ["left", x - far - wide, y - HEIGHT / 2, 0],
      ];
      for (const [side, from, up, moved] of places) {
        const box: [number, number, number, number] = [from, up, from + wide, up + HEIGHT];
        if (taken.some(([left, top, right, low]) => from < right && box[2] > left && up < low && box[3] > top))
          continue;
        const cut = from < first || box[2] > last ? CUT : 0;
        const crossed = cut + (near.get(one.id) ?? []).filter((other) => through({ x, y }, other, box)).length;
        if (crossed < least) [least, best] = [crossed, [{ side, aside: moved, text }, box]];
        if (crossed === 0) break;
      }
    }
    if (!best) continue;
    named.set(one.id, best[0]);
    taken.push(best[1]);
  }
  return named;
}

/** How much of its size a dot has where many stand close together; closer by, each has all of it. */
const partOf = (crowd: number, zoom: number) => Math.max(0.4, Math.min(1, (crowd * zoom) / 26));

const BESIDE: Record<Side, string> = {
  below: "top-full left-1/2 -translate-x-1/2",
  above: "bottom-full left-1/2 -translate-x-1/2",
  right: "left-full top-1/2 -translate-y-1/2 pl-0.5",
  left: "right-full top-1/2 -translate-y-1/2 pr-0.5",
};
/** A dot drawn smaller leaves a gap to its name: the name comes closer by as much. */
const CLOSER = { below: "marginTop", above: "marginBottom", right: "marginLeft", left: "marginRight" } as const;

const MIDDLE = "!top-1/2 !left-1/2 !size-0 !min-h-0 !min-w-0 !border-0 !opacity-0";

function Dot({ id, data: { one } }: NodeProps<DotNode>) {
  const net = use(NetContext);
  // Dots and names keep their size on the screen: zooming in makes room between them.
  const { zoom } = useViewport();
  if (!net) return null;
  const place = net.named.get(id);
  const { size, lit = true, hollow } = one;
  const part = partOf(net.crowd, zoom);
  const dot = one.drawing ?? (
    <span
      aria-hidden
      style={{ width: size, height: size }}
      className={cn(
        "block rounded-full",
        hollow
          ? "border border-dashed border-muted-foreground bg-background"
          : lit
            ? "bg-primary"
            : "bg-muted-foreground",
      )}
    />
  );
  return (
    <div
      style={{ transform: `translate(-50%, -50%) scale(${1 / zoom})` }}
      className={cn("relative", !lit && "opacity-25")}
    >
      {hollow ? (
        dot
      ) : (
        <Button
          type="button"
          variant="ghost"
          data-net-dot={id}
          tabIndex={net.focused === id ? 0 : -1}
          aria-label={one.label ?? one.title}
          title={one.title}
          onFocus={() => net.focus(id)}
          onClick={() => net.open(id)}
          onKeyDown={(event: KeyboardEvent) => {
            if (net.go(id, event.key)) event.preventDefault();
          }}
          style={{ transform: `scale(${part})` }}
          // The library lets presses through its dots, and what lies below may be the wide edge of a line.
          className="pointer-events-auto block h-auto rounded-full p-0.5 hover:bg-accent"
        >
          {dot}
        </Button>
      )}
      {/* The lines end in the middle of the dot. */}
      <Handle type="source" position={Position.Top} isConnectable={false} className={MIDDLE} />
      <Handle type="target" position={Position.Top} isConnectable={false} className={MIDDLE} />
      {place && (
        <span
          aria-hidden
          style={{ marginLeft: place.aside || undefined, [CLOSER[place.side]]: (size * (part - 1)) / 2 }}
          className={cn(
            "pointer-events-none absolute whitespace-nowrap text-xs",
            BESIDE[place.side],
            hollow && "text-muted-foreground",
          )}
        >
          {place.text}
        </span>
      )}
    </div>
  );
}
const TYPES = { dot: Dot };

type Props = {
  label: string;
  dots: readonly NetDot[];
  lines: readonly NetLine[];
  middle?: string;
  onOpen: (id: string) => void;
  onLine?: (line: NetLine) => void;
};

function Canvas({ label, dots, lines, middle, onOpen, onLine }: Readonly<Props>) {
  const { screenToFlowPosition, flowToScreenPosition, setCenter, setViewport, getZoom } = useReactFlow();
  const wrapper = usePageSwipes();
  // Only what stands there and how it hangs together decides the places: another choice or a thicker line moves nothing.
  const shape = JSON.stringify([dots.map(({ id }) => id), lines.map(({ source, target }) => [source, target])]);
  const laid = useMemo(() => {
    const [ids, pairs] = JSON.parse(shape) as [string[], [string, string][]];
    return spots(
      ids,
      pairs.map(([source, target]) => ({ source, target })),
      middle,
    );
  }, [shape, middle]);
  const [box, setBox] = useState({ width: 0, height: 0 });
  const at = useMemo(() => filling(laid, box.width, box.height), [laid, box]);
  const [step, setStep] = useState(1);
  const crowd = useMemo(() => between(at), [at]);
  const [fits, setFits] = useState(0);
  // All of it is in sight at first, again when the box or what stands in it changes, and after a press on the button.
  // biome-ignore lint/correctness/useExhaustiveDependencies: a press asks for it once more
  useLayoutEffect(() => {
    if (box.width) void setViewport(viewOf(at, box.width, box.height));
  }, [at, box, setViewport, fits]);
  useLayoutEffect(() => {
    const element = wrapper.current;
    if (!element) return;
    const watcher = new ResizeObserver(() =>
      setBox((now) =>
        now.width === element.clientWidth && now.height === element.clientHeight
          ? now
          : { width: element.clientWidth, height: element.clientHeight },
      ),
    );
    watcher.observe(element);
    return () => watcher.disconnect();
  }, [wrapper]);
  const open = dots.filter(({ hollow }) => !hollow);
  const [chosen, setFocused] = useState("");
  const first = middle ?? [...open].sort((a, b) => b.weight - a.weight)[0]?.id ?? "";
  const focused = open.some(({ id }) => id === chosen) ? chosen : first;
  // The library hides a new dot until it has measured it, and what is hidden loses the focus. So the dots stay the same
  // while the focus goes from one to the next, and bring their measure along.
  const nodes = useMemo(
    () =>
      dots.map(
        (one): DotNode => ({
          id: one.id,
          type: "dot",
          position: at.get(one.id) ?? { x: 0, y: 0 },
          data: { one },
          measured: { width: 1, height: 1 },
          focusable: false,
          selectable: false,
        }),
      ),
    [dots, at],
  );
  const back = new Set(dots.filter(({ lit }) => lit === false).map(({ id }) => id));
  const nameOf = new Map(dots.map(({ id, title }) => [id, title]));
  const byId = new Map(lines.map((line) => [`${line.source}>${line.target}`, line]));
  const edges: Edge[] = [...byId].map(([id, { source, target, title, width = 1, dashed, chosen: picked }]) => ({
    id,
    source,
    target,
    type: "straight",
    ariaLabel: title ?? `${nameOf.get(source) ?? ""}, ${nameOf.get(target) ?? ""}`,
    interactionWidth: onLine ? NEAR : 0,
    style: {
      stroke: picked ? "var(--color-primary)" : "var(--color-muted-foreground)",
      strokeWidth: width,
      strokeDasharray: dashed ? "3 4" : undefined,
      opacity: back.has(source) || back.has(target) ? 0.12 : picked ? 0.9 : 0.5,
      cursor: onLine ? "pointer" : "default",
    },
  }));
  const go = (from: string, key: string) => {
    const real = new Map(
      open.flatMap(({ id }): [string, Spot][] => {
        const spot = at.get(id);
        return spot ? [[id, spot]] : [];
      }),
    );
    const next = nextSpot(real, from, key);
    if (!next) return key.startsWith("Arrow");
    const spot = real.get(next);
    const seen = wrapper.current?.getBoundingClientRect();
    if (spot && seen) {
      const { x, y } = flowToScreenPosition(spot);
      // Only one that is out of sight moves the picture.
      if (x < seen.left + NEAR || x > seen.right - NEAR || y < seen.top + NEAR || y > seen.bottom - NEAR)
        void setCenter(spot.x, spot.y, { zoom: getZoom() });
    }
    wrapper.current?.querySelector<HTMLElement>(`[data-net-dot="${CSS.escape(next)}"]`)?.focus({ preventScroll: true });
    return true;
  };
  const nearest = (event: MouseEvent) => {
    const { x, y } = screenToFlowPosition({ x: event.clientX, y: event.clientY });
    let [best, least]: [string | null, number] = [null, NEAR / getZoom()];
    for (const one of open) {
      const spot = at.get(one.id);
      const far = spot ? Math.hypot(spot.x - x, spot.y - y) : Number.POSITIVE_INFINITY;
      if (far < least) [best, least] = [one.id, far];
    }
    if (best) onOpen(best);
  };
  const pressed = (event: MouseEvent, { id, source, target }: Edge) => {
    const [from, to, line] = [at.get(source), at.get(target), byId.get(id)];
    if (!from || !to || !line) return;
    const here = screenToFlowPosition({ x: event.clientX, y: event.clientY });
    const reach = Math.min(END / getZoom(), Math.hypot(from.x - to.x, from.y - to.y) / 3);
    const end = [source, target].find((one) => {
      const spot = at.get(one);
      return spot && open.some((dot) => dot.id === one) && Math.hypot(spot.x - here.x, spot.y - here.y) < reach;
    });
    if (end) onOpen(end);
    else onLine?.(line);
  };
  // The names are chosen anew only when the zoom has changed by a step, not at each pixel of a pinch.
  const zoomed = ({ zoom }: Viewport) => setStep(2 ** (Math.floor(Math.log2(zoom) * 3) / 3));
  const named = namedAt(dots, lines, at, step, partOf(crowd, step));
  return (
    <NetContext value={{ crowd, named, focused, open: onOpen, go, focus: setFocused }}>
      <div
        ref={wrapper}
        className={cn(
          "overflow-hidden rounded-lg border border-border",
          dots.length > FEW ? "h-[min(70dvh,40rem)]" : "h-[min(50dvh,24rem)]",
        )}
      >
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={TYPES}
          nodeOrigin={[0, 0]}
          onPaneClick={nearest}
          onEdgeClick={pressed}
          onInit={(flow) => zoomed(flow.getViewport())}
          onMove={(_, viewport) => zoomed(viewport)}
          minZoom={0.1}
          maxZoom={3}
          nodesDraggable={false}
          nodesConnectable={false}
          nodesFocusable={false}
          edgesFocusable={false}
          zoomOnScroll={false}
          preventScrolling={false}
          aria-label={label}
          proOptions={{ hideAttribution: true }}
        >
          <Controls
            showInteractive={false}
            showFitView={false}
            orientation="horizontal"
            className="!overflow-hidden !rounded-lg !border !border-border !shadow-sm [&_button]:!border-border [&_button:hover]:!bg-accent [&_svg]:!fill-current pointer-coarse:[&_button]:!size-11"
          >
            <ControlButton onClick={() => setFits(fits + 1)} title={t("net.all")} aria-label={t("net.all")}>
              <Maximize aria-hidden className="!fill-none" />
            </ControlButton>
          </Controls>
        </ReactFlow>
      </div>
    </NetContext>
  );
}

export function Net(props: Readonly<Props>) {
  return (
    <ReactFlowProvider>
      <Canvas {...props} />
    </ReactFlowProvider>
  );
}

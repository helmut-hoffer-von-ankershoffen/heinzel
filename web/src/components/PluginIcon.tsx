// A plugin's own icon (`plugin_icon`, ADR 0056): the server checked the SVG and says where it is; the app draws it as
// an image, so nothing in the file runs or reaches the page, and its colours stay. It takes the closed icon's place
// wherever it is given, and the closed icon comes back when there is none or it doesn't load.
import { type ComponentType, useState } from "react";
import { cn } from "@/lib/utils";

type IconProps = { className?: string; "aria-hidden"?: boolean | "true" };
export type AppIcon = ComponentType<IconProps> & { ownColours?: boolean };

/** Only the web head's own icon route: a value from anywhere else is never loaded. */
const ROUTE = /^\/plugin-icons\/[a-z0-9.-]+\/[a-z0-9-]+\/[0-9a-f]{64}\.svg$/;

function PluginImage({
  src,
  fallback: Fallback,
  className,
  ...rest
}: IconProps & { src: string; fallback: AppIcon | undefined }) {
  const [failed, setFailed] = useState(false);
  if (failed) return Fallback ? <Fallback className={className} {...rest} /> : null;
  return (
    <img
      {...rest}
      src={src}
      alt=""
      draggable={false}
      data-plugin-icon=""
      className={cn("size-4 shrink-0 object-contain", className)}
      onError={() => setFailed(true)}
    />
  );
}

const made = new Map<string, Map<AppIcon | undefined, AppIcon>>();

/** The icon to draw: the plugin's image at `src`, else `fallback`. The same pair gives the same component. */
export function ownIcon<F extends AppIcon | undefined>(src: string | null | undefined, fallback: F): AppIcon | F {
  if (!src || !ROUTE.test(src)) return fallback;
  const bySource = made.get(src) ?? new Map<AppIcon | undefined, AppIcon>();
  made.set(src, bySource);
  let found = bySource.get(fallback);
  if (!found) {
    found = Object.assign((props: IconProps) => <PluginImage {...props} src={src} fallback={fallback} />, {
      ownColours: true,
    });
    bySource.set(fallback, found);
  }
  return found;
}

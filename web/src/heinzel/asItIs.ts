import { useHeinzelSessions } from "@/api/queries";
import type { components } from "@/api/schema";
import type { HeinzelLook } from "@/components/heinzel";
import { appearanceLook } from "@/heinzel/look";

type Appearance = components["schemas"]["HeinzelAppearance"];

/**
 * How a Heinzel is now, for a card that stays after the press on it: what hz answered then is not how it is any more
 * once somebody took it back or changed it again. It only looks at the list the page has, and never asks for it.
 */
export function useAsItIs(
  sessionId: string,
  then: { name: string; appearance?: Appearance | null },
): { name: string; look: HeinzelLook } {
  const list = useHeinzelSessions(false).data;
  const { name, appearance } = list?.sessions?.find((one) => one.session_id === sessionId) ?? then;
  return { name, look: appearanceLook(appearance) };
}

import type { components } from "@/api/schema";
import type { HeinzelLook } from "@/components/heinzel";
import { appearanceLook } from "@/heinzel/look";
import { useNow } from "@/heinzel/news";

type Appearance = components["schemas"]["HeinzelAppearance"];

/**
 * How a Heinzel is now, for a card that stays after the press on it: what hz answered then is not how it is any more
 * once somebody took it back or changed it again. It asks for nothing: the news and the list this page has say it.
 */
export function useAsItIs(
  sessionId: string,
  then: { name: string; appearance?: Appearance | null },
): { name: string; look: HeinzelLook } {
  const { name = then.name, look } = useNow(sessionId, { name: then.name, look: then.appearance ?? undefined });
  return { name, look: appearanceLook(look) };
}

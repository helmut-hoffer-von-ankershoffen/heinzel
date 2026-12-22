// Sound that plays holds off the desktop app's own restart for an update; the updates feature only knows the hold.
import { useEffect } from "react";
import { registerAppUse } from "@/features/runtime/updates/work";
import { albumState } from "./album";
import { soundState } from "./store";

export function useSoundHoldsRestart(): void {
  useEffect(
    () =>
      registerAppUse(() => {
        const sound = soundState();
        return sound.playing || sound.voice || albumState()?.playing === true;
      }),
    [],
  );
}

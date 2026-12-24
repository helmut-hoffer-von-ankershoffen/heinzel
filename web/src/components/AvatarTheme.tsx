import { createContext, type ReactNode, useContext } from "react";
import { useSelectedTheme } from "@/layout/ThemeTokens";
import type { ThemeLook } from "./heinzel";

const AvatarTheme = createContext<ThemeLook | undefined>(undefined);

/** Theme decoration follows the same selected theme as the app; without a provider the drawing stays original. */
export function AvatarThemeProvider({ children }: { children: ReactNode }) {
  const selected = useSelectedTheme();
  const value = selected?.heinzel ? { ...selected.heinzel, assets: selected.heinzel_assets } : undefined;
  return <AvatarTheme value={value}>{children}</AvatarTheme>;
}

export const useAvatarTheme = () => useContext(AvatarTheme);

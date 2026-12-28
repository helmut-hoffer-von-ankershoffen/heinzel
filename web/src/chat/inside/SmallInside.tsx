// The place of the small "Inside NAME" in its chat: a column at the right, or where the two don't fit beside each other
// a sheet from below. The view itself is put in by the host.
import { useContext } from "react";
import { t } from "@/i18n";
import { Frame } from "./Frame";
import { ChatPlaceContext, type InsideControl } from "./place";
import { useSlotRef } from "./slots";

export function SmallInside({ of, sessionId, name }: Readonly<{ of: InsideControl; sessionId: string; name: string }>) {
  const { panel } = useContext(ChatPlaceContext);
  const place = useSlotRef("small", sessionId);
  if (!of.small) return null;
  return (
    <Frame
      form={panel === "sheet" ? "sheet" : "column"}
      label={t("inside.title", { name })}
      opener={of.opener}
      onClose={of.close}
    >
      <div ref={place} className="flex min-h-0 flex-1 flex-col" />
    </Frame>
  );
}

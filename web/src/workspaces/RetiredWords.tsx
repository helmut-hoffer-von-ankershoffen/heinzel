// Why a Heinzel takes no message here: it is retired, or it moved to another workspace of yours (ADR 0225).
import { t } from "@/i18n";
import { useMove } from "./moves";

export function RetiredWords({ heinzel }: Readonly<{ heinzel: string }>) {
  const { data } = useMove(heinzel);
  return (
    <p role="status" className="flex-1">
      {data && data.way !== "here" ? data.says : t("durable.retired")}
    </p>
  );
}

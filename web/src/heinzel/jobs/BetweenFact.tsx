// What several places on one card mean together (ADR 0197): words may travel from one to the other.
import { Shuffle } from "lucide-react";
import { t } from "@/i18n";
import { Fact } from "./Facts";
import type { Access } from "./types";

export const BetweenFact = ({ access }: { access: Access }) =>
  access.may.filter(({ kind }) => kind === "tools").length > 1 && (
    <Fact icon={Shuffle}>{t("jobs.places.between")}</Fact>
  );

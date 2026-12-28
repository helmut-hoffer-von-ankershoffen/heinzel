// What stands where a retired Heinzel would take a message, and above what it did: the way to bring it back. One that
// moved to another workspace of yours is retired here too (ADR 0225); of it hz says where it lives now, for only its
// new home can change it.
import type { SchemaSessionSnapshot } from "@/api/schema";
import { LifecycleSection } from "@/features/runtime/LifecycleSection";
import { useMove } from "@/workspaces/moves";
import { MoveSection } from "./MoveSection";

export function Retired({ snapshot }: Readonly<{ snapshot: SchemaSessionSnapshot }>) {
  const move = useMove(snapshot.session_id);
  if (move.isPending) return null; // no press that would be refused a moment later
  if (move.data && move.data.way !== "here") return <MoveSection heinzel={snapshot.session_id} name={snapshot.name} />;
  return <LifecycleSection snapshot={snapshot} part="restore" />;
}

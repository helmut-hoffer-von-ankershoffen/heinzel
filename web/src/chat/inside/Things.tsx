// "In this chat": the photos, files and folders one gave this Heinzel. A press shows one large; what is taken away is no
// longer told to it. Nothing stands here as long as nothing was given.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { X } from "lucide-react";
import { lazy, Suspense, useRef, useState } from "react";
import { keys } from "@/api/keys";
import { ThingSign } from "@/chat/add/AddedRow";
import { dropThing, sentThings } from "@/chat/add/server";
import { about } from "@/chat/add/size";
import type { Thing } from "@/chat/add/types";
import { PaneAction } from "@/components/PaneActions";
import { NavRow } from "@/components/ui/nav-row";
import { t } from "@/i18n";
import { Block, NotYet } from "./Block";

const BigView = lazy(() => import("@/chat/add/BigView"));

function Face({ thing }: { thing: Thing }) {
  return (
    <>
      <ThingSign kind={thing.kind} />
      <span className="min-w-0 flex-1 text-left">
        <span className="block truncate text-sm">{thing.name}</span>
        <span className="block text-xs text-muted-foreground">{about(thing)}</span>
      </span>
    </>
  );
}

export function Things({ sessionId, newest }: Readonly<{ sessionId: string; newest: string }>) {
  const client = useQueryClient();
  const [look, setLook] = useState<Thing | null>(null);
  const opener = useRef<HTMLElement | null>(null);
  const read = useQuery({
    queryKey: keys.heinzel.things.of(sessionId, newest),
    queryFn: () => sentThings(sessionId),
    placeholderData: (previous) => previous,
    retry: false,
  });
  const drop = useMutation({
    mutationFn: (thing: Thing) => dropThing(sessionId, thing.id),
    onSettled: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: keys.heinzel.things.all(sessionId) }),
        client.invalidateQueries({ queryKey: keys.heinzel.room.all(sessionId) }),
      ]),
  });
  const things = read.data ?? [];
  if (!read.isError && things.length === 0) return null;
  return (
    <Block title={t("inside.things")}>
      {read.isError ? (
        <NotYet read={read} failed={t("inside.failed")} />
      ) : (
        <ul className="flex flex-col">
          {things.map((thing) => (
            <li key={thing.id} className="flex min-h-12 items-center gap-1">
              {thing.kind === "folder" || !thing.here ? (
                <span className="flex min-w-0 flex-1 items-center gap-3">
                  <Face thing={thing} />
                </span>
              ) : (
                <NavRow
                  title={t("inside.things.look", { name: thing.name })}
                  onClick={(event) => {
                    opener.current = event.currentTarget;
                    setLook(thing);
                  }}
                  className="-mx-2 min-w-0 flex-1"
                >
                  <Face thing={thing} />
                </NavRow>
              )}
              <PaneAction ghost icon={X} disabled={drop.isPending} onClick={() => drop.mutate(thing)}>
                {t("inside.things.awayLabel", { name: thing.name })}
              </PaneAction>
            </li>
          ))}
        </ul>
      )}
      {drop.isError && (
        <p role="alert" className="text-sm">
          {t("inside.things.failed")}
        </p>
      )}
      {look && (
        <Suspense fallback={null}>
          <BigView sessionId={sessionId} thing={look} opener={opener} onClose={() => setLook(null)} />
        </Suspense>
      )}
    </Block>
  );
}

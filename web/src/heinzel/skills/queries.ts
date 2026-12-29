// The skills of your Heinzels as the API gives them (`hz heinzel skills`), and every press on them (ADR 0237).
import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { layOver, layOverAll, takeIn, takeInAll } from "@/api/overlay";
import type { components } from "@/api/schema";
import { tellOtherWindows } from "@/heinzel/changed";
import type { Full } from "@/heinzel/jobs/types";
import { usePress } from "@/heinzel/press";

type Schemas = components["schemas"];
export type HeinzelSkills = Full<Schemas["HeinzelSkills"]>;
export type SkillRow = HeinzelSkills["skills"][number];
export type SkillUser = SkillRow["users"][number];
export type Skill = Full<Schemas["SkillShown"]>;
export type SkillVersion = Skill["versions"][number];

export const useSkills = (away = false) =>
  useQuery({
    queryKey: keys.heinzel.skills.list(away),
    queryFn: async () => (await unwrap(api.GET("/heinzel/skills", { params: { query: { away } } }))) as HeinzelSkills,
    retry: false,
  });

/** All that has to do with skills for one Heinzel: what it can go by, what is off for it, and what waits. `newest` is
 * the newest message of its chat: an answer can have written one. */
export const useSkillsOf = (sessionId: string, newest: string) =>
  useQuery({
    queryKey: keys.heinzel.skills.of(sessionId, newest),
    queryFn: async () =>
      (await unwrap(api.GET("/heinzel/skills", { params: { query: { heinzel: sessionId } } }))) as HeinzelSkills,
    // While a new message makes it read again, what it said stays: never what another Heinzel's said.
    placeholderData: (previous, query) => (query?.queryKey[3] === sessionId ? previous : undefined),
    retry: false,
  });

export const useSkill = (name: string, number: number | null) =>
  useQuery({
    queryKey: keys.heinzel.skills.one(name, number),
    queryFn: async () => (await unwrap(api.GET("/heinzel/skill", { params: { query: { name, number } } }))) as Skill,
    retry: false,
  });

/** Reads anew after a press. A first read that still runs began before it: it would be joined, and tell what stood then. */
const readAnew = async (client: QueryClient, which: { queryKey: readonly string[] }) => {
  await client.cancelQueries(which);
  await client.invalidateQueries(which);
};

const { lists, one: only } = keys.heinzel.skills;

/** What hz answers is what stands now, for whom it is on in the lists, too; those are read again. */
async function keep(client: QueryClient, skill: Skill) {
  await takeIn(client, only(skill.name, null), skill);
  await takeInAll<HeinzelSkills>(client, lists, (now) => ({
    ...now,
    skills: now.skills.map((one) => (one.name === skill.name ? { ...one, users: skill.users } : one)),
  }));
  void readAnew(client, { queryKey: keys.heinzel.skills.lists });
  tellOtherWindows();
}

export type Written = Schemas["heinzel_skill_save_Input"];

export function useSaveSkill() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (body: Written) => (await unwrap(api.POST("/heinzel/skill-save", { body }))) as Skill,
    onSuccess: (skill) => keep(client, skill),
  });
}

export type Press =
  | { do: "retire" | "bring-back" }
  /** The version on the screen: if another one counts by now, hz takes nothing back and says so. */
  | { do: "undo"; version?: number }
  | { do: "back-to"; number: number }
  | { do: "allow"; saw: string }
  | { do: "switch"; heinzel: string; on: boolean };

/** Take back what is on the screen. An hz that does not tell of versions in its list refuses a body that names one. */
export const undoOf = (skill: SkillRow | Skill): Extract<Press, { do: "undo" }> => ({
  do: "undo",
  version: skill.now ? skill.version : undefined,
});

/** Whether there is a change left to take back, by the rule of `SkillShelf.undo`: what was taken back already does not
 * count, and what comes before the first version is the trash, which has a button of its own. */
export function canUndo(skill: SkillRow | Skill): boolean {
  const known = "versions" in skill ? skill.versions : [skill.now, skill.made];
  let at = skill.version;
  for (;;) {
    const undoes = known.find((one) => one?.number === at)?.undoes;
    if (!undoes) return at > 1;
    at = undoes - 1;
  }
}

async function send(name: string, press: Press): Promise<Skill> {
  switch (press.do) {
    case "undo": {
      const body = (press.version ? { name, version: press.version } : { name }) as Schemas["heinzel_skill_undo_Input"];
      return (await unwrap(api.POST("/heinzel/skill-undo", { body }))) as Skill;
    }
    case "retire":
      return (await unwrap(api.POST("/heinzel/skill-retire", { body: { name } }))) as Skill;
    case "bring-back":
      return (await unwrap(api.POST("/heinzel/skill-bring-back", { body: { name } }))) as Skill;
    case "back-to":
      return (await unwrap(api.POST("/heinzel/skill-back-to", { body: { name, number: press.number } }))) as Skill;
    case "allow":
      return (await unwrap(api.POST("/heinzel/skill-allow", { body: { name, saw: press.saw } }))) as Skill;
    case "switch":
      return (await unwrap(
        api.POST("/heinzel/skill-switch", { body: { name, heinzel: press.heinzel, on: press.on } }),
      )) as Skill;
  }
}

/** Whom it is on for, once one Heinzel is switched. */
function switched<T extends Pick<Skill, "users">>(skill: T, heinzel: string, on: boolean): T {
  const users = skill.users.some((one) => one.heinzel === heinzel)
    ? skill.users.map((one) => (one.heinzel === heinzel ? { ...one, off: !on } : one))
    : [...skill.users, { heinzel, name: "", off: !on, jobs: [], last: null, times: 0 }];
  return { ...skill, users };
}

type Pressed = { name: string; press: Press };

/** One press on a skill; whatever comes of it, what stands now is shown before anything is pressed again. */
export function usePressSkill() {
  const client = useQueryClient();
  return usePress<Skill, Pressed>(
    "",
    ({ name, press }) => (press.do === "switch" ? `${name} ${press.heinzel}` : `${name} itself`),
    {
      send: ({ name, press }) => send(name, press),
      shows: ({ name, press }) => {
        if (press.do !== "switch") return undefined;
        const { heinzel, on } = press;
        const off = [
          layOver<Skill>(client, only(name, null), (skill) => switched(skill, heinzel, on)),
          layOverAll<HeinzelSkills>(client, lists, (now) => ({
            ...now,
            skills: now.skills.map((one) => (one.name === name ? switched(one, heinzel, on) : one)),
          })),
        ];
        return () => {
          for (const each of off) each();
        };
      },
      takes: (skill) => keep(client, skill),
      refused: () => client.invalidateQueries({ queryKey: keys.heinzel.skills.all }),
    },
  );
}

export function useDropSkill() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/heinzel/skill-drop", { body: { name } })),
    onSettled: () => {
      tellOtherWindows();
      return readAnew(client, { queryKey: keys.heinzel.skills.all });
    },
  });
}

/** Skills that were deleted on another Mac together with others: they go here too, or stay on all. */
export function useDecideLeaving() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { names: string[]; keep: boolean }) =>
      unwrap(api.POST("/heinzel/skill-deleted-there", { body })),
    onSettled: () => {
      tellOtherWindows();
      return readAnew(client, { queryKey: keys.heinzel.skills.all });
    },
  });
}

export type Found = { place?: string; files?: Record<string, string> };
/** What it is called here, and the text a person has read. */
export type Yes = { name: string; seen: string };

/** Shows a skill from somewhere else; with `seen` it comes in, and only if it is still the text that was shown. */
export function useBringIn() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ place = "", files, name = "", seen = "" }: Found & Partial<Yes>) =>
      (await unwrap(api.POST("/heinzel/skill-bring-in", { body: { place, files, name, seen } }))) as Skill,
    onSuccess: (skill, { seen }) => {
      if (seen) keep(client, skill);
    },
  });
}

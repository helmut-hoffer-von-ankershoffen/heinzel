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
export type Skill = Full<Schemas["SkillShown"]>;

export const useSkills = (away = false) =>
  useQuery({
    queryKey: keys.heinzel.skills.list(away),
    queryFn: async () => (await unwrap(api.GET("/heinzel/skills", { params: { query: { away } } }))) as HeinzelSkills,
    retry: false,
  });

/** The skills one Heinzel can go by, whether each is on for it, and when it last used it. */
export function useSkillsOf(sessionId: string) {
  const skills = (useSkills().data?.skills ?? []).filter((one) => one.state === "on" && !one.comes_with);
  return skills.map((skill) => {
    const user = skill.users.find((one) => one.heinzel === sessionId);
    return { skill, on: !user?.off, last: user?.last ?? null };
  });
}

export const useSkill = (name: string, number: number | null) =>
  useQuery({
    queryKey: keys.heinzel.skills.one(name, number),
    queryFn: async () => (await unwrap(api.GET("/heinzel/skill", { params: { query: { name, number } } }))) as Skill,
    retry: false,
  });

const { lists, one: only } = keys.heinzel.skills;

/** What hz answers is what stands now, for whom it is on in the lists, too; those are read again. */
async function keep(client: QueryClient, skill: Skill) {
  await takeIn(client, only(skill.name, null), skill);
  await takeInAll<HeinzelSkills>(client, lists, (now) => ({
    ...now,
    skills: now.skills.map((one) => (one.name === skill.name ? { ...one, users: skill.users } : one)),
  }));
  void client.invalidateQueries({ queryKey: keys.heinzel.skills.lists });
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
  | { do: "undo" | "retire" | "bring-back" }
  | { do: "back-to"; number: number }
  | { do: "allow"; saw: string }
  | { do: "switch"; heinzel: string; on: boolean };

async function send(name: string, press: Press): Promise<Skill> {
  switch (press.do) {
    case "undo":
      return (await unwrap(api.POST("/heinzel/skill-undo", { body: { name } }))) as Skill;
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
      return client.invalidateQueries({ queryKey: keys.heinzel.skills.all });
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

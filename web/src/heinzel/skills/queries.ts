// The skills of your Heinzels as the API gives them (`hz heinzel skills`), and every press on them (ADR 0237).
import { type QueryClient, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import type { Full } from "@/heinzel/jobs/types";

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

/** What hz answers is what stands now; the lists are read again. */
function keep(client: QueryClient, skill: Skill) {
  client.setQueryData(keys.heinzel.skills.one(skill.name, null), skill);
  void client.invalidateQueries({ queryKey: keys.heinzel.skills.lists });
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

/** One press on a skill; whatever comes of it, what stands now is shown before anything is pressed again. */
export function usePressSkill() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ name, press }: { name: string; press: Press }) => send(name, press),
    onSuccess: (skill) => keep(client, skill),
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.skills.all }),
  });
}

export function useDropSkill() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => unwrap(api.POST("/heinzel/skill-drop", { body: { name } })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.skills.all }),
  });
}

/** Skills that were deleted on another Mac together with others: they go here too, or stay on all. */
export function useDecideLeaving() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { names: string[]; keep: boolean }) =>
      unwrap(api.POST("/heinzel/skill-deleted-there", { body })),
    onSettled: () => client.invalidateQueries({ queryKey: keys.heinzel.skills.all }),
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

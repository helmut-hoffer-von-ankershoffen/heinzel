// Two tasks on a trigger for the made-up hz of a Heinzel's page: frost at either of two places, in English, and one with
// twelve parts, in German. The rules are written as `_rule_words.py` writes them; the values are made up.
const at = (minutes) => new Date(Date.now() + minutes * 60_000).toISOString();

export const RULES = {
  frost: {
    when: {
      any: [
        {
          of: "degrees",
          at: "p-home",
          less: 0,
          back: 2,
        },
        {
          of: "degrees",
          at: "p-work",
          less: 0,
          back: 2,
        },
      ],
    },
    wake: "true",
    said: {
      en: "when either it is below 0 °C at home (until above 2 °C) or it is below 0 °C at work (until above 2 °C)",
      de: "wenn es zuhause unter 0 °C (bis über 2 °C) ist oder es bei der Arbeit unter 0 °C (bis über 2 °C) ist",
      expression: "degrees at Home less 0, back 2\nOR degrees at Work less 0, back 2",
    },
  },
  deep: {
    when: {
      all: [
        {
          any: [
            {
              of: "degrees",
              at: "p-home",
              less: 0,
              back: 2,
            },
            {
              all: [
                {
                  of: "weather",
                  at: "p-work",
                  is: "storm",
                },
                {
                  of: "near",
                  at: "p-work",
                  is: false,
                },
              ],
            },
            {
              not: {
                of: "light",
                at: "p-g",
                is: true,
              },
            },
          ],
        },
        {
          of: "clock",
          more: "07:30",
        },
        {
          of: "clock",
          less: "20:00",
        },
        {
          not: {
            of: "on_battery",
            is: true,
          },
        },
        {
          any: [
            {
              of: "weekday",
              is: ["sat", "sun"],
            },
            {
              not: {
                of: "distance",
                at: "p-work",
                more: 12.5,
                back: 11,
              },
            },
            {
              of: "battery",
              less: 20,
              back: 25,
            },
          ],
        },
        {
          of: "mac_busy",
          is: false,
        },
        {
          of: "network",
          is: true,
        },
      ],
    },
    wake: "both",
    said: {
      en: "each time this begins or ends: (either it is below 0 °C at home (until above 2 °C), or (there is a thunderstorm at work, and also you are not at work), or the sun is down at “Garden”), and also it is from 07:30 on, and also it is before 20:00, and also your Mac is plugged in, and also (either it is the weekend, or it is not so that (you are more than 12.5 km from work (until under 11 km)), or the battery of your Mac is below 20 % (until above 25 %)), and also your Mac is calm, and also your Mac has a network",
      de: "jedes Mal, wenn das beginnt oder endet: (es zuhause unter 0 °C (bis über 2 °C) ist, oder (es bei der Arbeit gewittert, und außerdem du nicht bei der Arbeit bist), oder bei „Garden“ die Sonne untergegangen ist), und außerdem es ab 07:30 Uhr ist, und außerdem es vor 20:00 Uhr ist, und außerdem dein Mac am Strom hängt, und außerdem (es Wochenende ist, oder nicht gilt, dass (du mehr als 12.5 km von der Arbeit weg bist (bis unter 11 km)), oder der Akku deines Mac unter 20 % ist (bis über 25 %)), und außerdem dein Mac Ruhe hat, und außerdem dein Mac ein Netz hat",
      expression:
        "(\n  degrees at Home less 0, back 2\n  OR (\n    weather at Work is storm\n    AND near at Work is no\n  )\n  OR NOT light at Garden is yes\n)\nAND clock more 07:30\nAND clock less 20:00\nAND NOT on battery is yes\nAND (\n  weekday is sat or sun\n  OR NOT distance at Work more 12.5, back 11\n  OR battery less 20, back 25\n)\nAND mac busy is no\nAND network is yes",
    },
  },
};

/** What each comparison says now, in the order they stand: its value, and whether that is so; null: not known. */
const NOW = {
  frost: [
    ["-2 °C", true],
    ["4 °C", false],
  ],
  deep: [
    ["3 °C", false],
    ["rain", false],
    [null, "your iPhone has not told where you are since yesterday"],
    ["no", false],
    ["08:12", true],
    ["08:12", true],
    ["no", false],
    ["tue", false],
    [null, "your iPhone has not told where you are since yesterday"],
    ["64 %", false],
    ["no", true],
    ["yes", true],
  ],
};

const part = ([value, so]) => ({
  known: value !== null,
  value: value ?? "",
  why: value === null ? so : "",
  holds: value === null ? null : so,
  since: value === null ? null : at(-95),
  looked_at: at(-4),
  next_look: at(11),
});

/** `task-rule` for one of them. */
export function taskRule(session_id, task_id, title, which, more = {}) {
  const rule = RULES[which];
  const values = [...NOW[which]];
  const lines = rule.said.expression.split("\n").map((line) => {
    const text = line.trim();
    const bracket = /^(?:AND |OR )?(?:NOT )?\($|^\)$/.test(text);
    return { depth: (line.length - line.trimStart().length) / 2, text, part: bracket ? null : part(values.shift()) };
  });
  const frost = which === "frost";
  return {
    ...{ session_id, task_id, title, runs_on: "trigger", active: true, switched_off: false, wake: rule.wake, lines },
    sentence: rule.said,
    outcome: frost ? true : null,
    since: frost ? at(-95) : null,
    looked_at: at(-1),
    changes: frost
      ? [
          {
            ...{ at: at(-95), late: false, became: true, woken: true, why: "" },
            because: ["degrees at Home: -2 °C", "degrees at Work: 4 °C"],
          },
          {
            ...{ at: at(-1500), late: true, became: true, woken: false, why: "it turned while the task was paused" },
            because: ["degrees at Home: -1 °C", "degrees at Work: 3 °C"],
          },
        ]
      : [],
    text: `Runs when this becomes true:\n${rule.said.expression}`,
    ...more,
  };
}

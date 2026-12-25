// A part of pointing that is not in the page's own bundle. Not `lazy` in a `Suspense`: React shows nothing for the
// parts it waits for, then holds them back until 300 ms have passed, also when they were loaded long before. That was
// nearly all of the time between the first press and the picker (bead abkh4).
import { type ComponentType, useEffect, useState } from "react";

export type Part<Props> = {
  /** Load it, once: a failed try is forgotten, so the next one asks again. */
  load: () => Promise<void>;
  /** The component, once it is loaded. */
  there: () => ComponentType<Props> | null;
};

export function part<Props>(load: () => Promise<{ default: ComponentType<Props> }>): Part<Props> {
  let there: ComponentType<Props> | null = null;
  let asked: Promise<void> | null = null;
  return {
    load: () => {
      asked ??= load().then(
        (module) => {
          there = module.default;
        },
        (error: unknown) => {
          asked = null;
          throw error;
        },
      );
      return asked;
    },
    there: () => there,
  };
}

/** Load it while nothing else is to do; one that fails now is asked for again when it is needed. */
export const warm = (wanted: Pick<Part<never>, "load">) => void wanted.load().catch(() => {});

/** `of`, at once if it is loaded, and `children` until then. */
export function Loaded<Props extends object>({
  of,
  props,
  children,
}: Readonly<{ of: Part<Props>; props: Props; children?: React.ReactNode }>) {
  const [failed, setFailed] = useState<{ error: unknown } | null>(null);
  const [, setLoaded] = useState(false);
  useEffect(() => {
    let gone = false;
    of.load().then(
      () => !gone && setLoaded(true),
      (error: unknown) => !gone && setFailed({ error }),
    );
    return () => {
      gone = true;
    };
  }, [of]);
  if (failed) throw failed.error; // the page's own error screen says it, and how to load the page again
  const There = of.there();
  return There ? <There {...props} /> : children;
}

// The page a Heinzel's page runs in holds the kit as its source is now (ADR 0244).
import { execFileSync } from "node:child_process";
import { test } from "vitest";
import { scaled } from "./timing.mjs";

test(
  "made-frame.html has the kit of web/src/made-kit",
  () => {
    execFileSync(process.execPath, ["made-kit.build.mjs", "--check"], {
      stdio: "pipe",
    });
  },
  scaled(30_000),
);

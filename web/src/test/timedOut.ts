import type { TestContext } from "vitest";

// A test that runs into its limit is reported, but nothing can end it: its code goes on in the same page as the tests
// after it. When it hangs inside React's `act`, no later test of the file ever sees a render, and one slow test read as
// 21 failures. What comes after it says nothing, so it is skipped with the name of the test to look at.
let timedOut: string | null = null;

/** Call before each test: skips it when an earlier one of this file was cut off at its limit. */
export function skipAfterTimeout({
  signal,
  skip,
  task,
  onTestFinished,
}: Pick<TestContext, "signal" | "skip" | "task" | "onTestFinished">): void {
  if (timedOut !== null) skip(`"${timedOut}" ran into its limit and may still be running`);
  onTestFinished(() => {
    if (signal.aborted) timedOut = task.name;
  });
}

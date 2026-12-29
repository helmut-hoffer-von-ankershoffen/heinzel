// The tab "Done" of "Look inside" (ADR 0242): what this Heinzel did to files, which tasks and sub-Heinzels of it have
// ended, and every call of a tool, back to its first day.
import type { ReactNode } from "react";
import type { PartProps } from "../parts";
import { Calls, Files, Works } from "./Lists";
import { useRenewed } from "./read";

/** `children`: what the Heinzel's page puts last. */
export default function Done({ children, ...props }: Readonly<PartProps & { children?: ReactNode }>) {
  useRenewed(props.sessionId, props.newest);
  return (
    <>
      <Files {...props} />
      <Works {...props} />
      <Calls {...props} />
      {children}
    </>
  );
}

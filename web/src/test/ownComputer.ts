// The Mac app on its own workspace: the one place where a chat keeps an unsent message on disk (`@/lib/keptDrafts`).
export function ownComputer(): void {
  (window as Window & { heinzelDesktop?: object }).heinzelDesktop = {
    workspaces: { currentName: async () => "This computer", open: async () => true },
  };
}

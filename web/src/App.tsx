// The routes and the app root.
import { useMemo, useState, useSyncExternalStore } from "react";
import { createBrowserRouter, Navigate, type RouteObject } from "react-router";
// The one of "react-router" leaves out `flushSync` without a word (useOpenChat).
import { RouterProvider } from "react-router/dom";
import { subscribeAuthority, token } from "@/api/token";
import { Providers, queryClient } from "@/app/providers";
import { askMeetings } from "@/calendar/meetings";
import { CopyCommand } from "@/components/common";
import { ErrorBoundary, RouteError } from "@/components/ErrorScreen";
import { HeinzelPage } from "@/heinzel/HeinzelPage";
import { SkillPage } from "@/heinzel/skills/SkillPage";
import { SkillsPage } from "@/heinzel/skills/SkillsPage";
import { Week } from "@/heinzel/week/Week";
import { t } from "@/i18n";
import { Shell } from "@/layout/Shell";
import { useSearchParams } from "@/lib/address";
import { NotePage } from "@/notes/NotePage";
import { Notes } from "@/notes/Notes";
import { Bookmarks } from "@/pages/Bookmarks";
import { Contract } from "@/pages/Contract";
import { Contracts } from "@/pages/Contracts";
import { Doctor } from "@/pages/Doctor";
import { DoctorActivity } from "@/pages/DoctorActivity";
import { GraphView } from "@/pages/graph/GraphView";
import { Heinzelmaennchen } from "@/pages/Heinzelmaennchen";
import { Home } from "@/pages/Home";
import { Assets, AssetTypes } from "@/pages/Inventory";
import { OrgChart, Team } from "@/pages/Organisation";
import { NotFound, Profile } from "@/pages/Profile";
import { WorkflowSource } from "@/pages/workflow/WorkflowSource";
import { InstalledPage } from "@/plugins/Views";
import { isRemoteWorkspace, RemoteWorkspaceSignIn, Splash, SplashGone } from "@/splash/Splash";
import { TopicPage } from "@/topics/TopicPage";

/** `/settings?q=…` from older links: Home with the settings dialog open, searching. */
function SettingsLink() {
  const [params] = useSearchParams();
  const q = params.get("q");
  return <Navigate replace to={`/?settings=${q ? `&q=${encodeURIComponent(q)}` : ""}`} />;
}

export const routes: RouteObject[] = [
  {
    element: <Shell />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <Home /> },
      { path: "settings", element: <SettingsLink /> },
      { path: "notifications", element: <Navigate replace to="/?panel=notifications" /> },
      { path: "heinzel", element: <Heinzelmaennchen /> },
      { path: "heinzel/skills", element: <SkillsPage /> },
      { path: "heinzel/skill/:name", element: <SkillPage /> },
      { path: "heinzel/week", element: <Week /> },
      { path: "heinzel/notes", element: <Notes /> },
      { path: "heinzel/note/:id", element: <NotePage /> },
      { path: "heinzel/topics", element: <Notes shows="topics" /> },
      { path: "heinzel/topic/:topic", element: <TopicPage /> },
      { path: "heinzel/:id", element: <HeinzelPage /> },
      { path: "contracts", element: <Contracts /> },
      { path: "contracts/source/:workspace/:session/:kind/:record/:started?", element: <WorkflowSource /> },
      { path: "contracts/:name", element: <Contract /> },
      { path: "graph", element: <GraphView /> },
      { path: "org", element: <OrgChart /> },
      { path: "team", element: <Team /> },
      { path: "inventory/types", element: <AssetTypes /> },
      { path: "inventory/assets", element: <Assets /> },
      { path: "doctor", element: <Doctor /> },
      { path: "doctor/activity", element: <DoctorActivity /> },
      { path: "bookmarks", element: <Bookmarks /> },
      { path: "profile", element: <Profile /> },
      { path: "plugins/*", element: <InstalledPage /> },
      { path: "*", element: <NotFound /> },
    ],
  },
];

let early: { client: ReturnType<typeof queryClient>; by: string | null } | null = null;

/** Ask for what the first screen shows before anything is drawn, so that it is there when the start picture leaves. */
export function askFirstScreen(): void {
  early = { client: queryClient(), by: token() };
  askMeetings(early.client);
}

/** The answers to the early questions, once and only for the sign-in that asked; every other one begins with none. */
function answersFor(held: string | null) {
  const client = early?.by === held ? early.client : queryClient();
  early = null;
  return client;
}

/** What the page shows without a token: how to get the link that has one. */
export function NoToken() {
  if (isRemoteWorkspace()) {
    return (
      <main className="mx-auto flex w-full max-w-md flex-col gap-3 p-4 text-sm">
        <RemoteWorkspaceSignIn />
      </main>
    );
  }
  return (
    <main className="mx-auto flex max-w-xl flex-col items-start gap-3 p-10">
      <h1 className="text-2xl font-semibold">{t("token.missingTitle")}</h1>
      <p className="text-sm text-muted-foreground">{t("token.missing")}</p>
      <CopyCommand command="hz ui serve" />
    </main>
  );
}

export function App({ hasToken }: { hasToken: boolean }) {
  // Signed out while it runs, because this device was removed: the pairing page, not a workspace full of errors.
  const held = useSyncExternalStore(subscribeAuthority, token);
  const [began] = useState(held !== null);
  const client = useMemo(() => answersFor(held), [held]);
  if (!hasToken || (began && held === null)) {
    return (
      <>
        <SplashGone />
        <NoToken />
      </>
    );
  }
  return (
    <Providers client={client}>
      <Splash />
      <ErrorBoundary>
        <RouterProvider router={createBrowserRouter(routes)} />
      </ErrorBoundary>
    </Providers>
  );
}

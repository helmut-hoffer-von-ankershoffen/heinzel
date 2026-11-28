# Content in focus: screen audit (8n9)

One row per screen and width, from `web/e2e/layout-audit.mjs` against an isolated `hz ui` with a fictional profile
(no plugins, onboarding closed), Chromium 1440x900 / 820x1180 / 390x844; WebKit gave the same rows. Checks map to
[design/README.md](../design/README.md) "Content in focus" (rules 1, 3, 4) and Actions rule 5 (44px touch targets).
`(shell)` lists the rail and footer once per width. Rerun: `node e2e/layout-audit.mjs URL OUT_DIR [webkit]` in `web/`.

Top offenders, for the fix beads: touch targets under 44px in the shell and in content buttons outside pane rows
(rule 5 is enforced only for `[data-pane-action]` today); `/contracts` uses a 15px spacing off the scale (rule 3).
No duplicate titles, empty bands or empty chrome were found on these screens.

| Screen | Width | Findings |
|---|---|---|
| `/` | desktop | ok |
| `/bookmarks` | desktop | ok |
| `/contracts` | desktop | spacing off scale: 15px |
| `/doctor` | desktop | ok |
| `/graph` | desktop | ok |
| `/heinzel` | desktop | ok |
| `/inventory/assets` | desktop | ok |
| `/inventory/types` | desktop | ok |
| `/notifications` | desktop | ok |
| `/org` | desktop | ok |
| `/profile` | desktop | ok |
| `/settings` | desktop | ok |
| `/team` | desktop | ok |
| `(shell)` | tablet | targets < 44px: Expand navigation, Today, Notifications, Search, Heinzelmännchen, Team graph, Team roster, Choose a soundscape, Switch between light and dark, Mira Example, Open a terminal, Open calendar, Refresh, Chat with your Heinzelmännchen, Page, Chat, v0.9.58, Updates available, off, 0 Heinzelmännchen, off, System health, warning, Calendar: Calendar not connected, error, Background service not installed, off, 1Who you are, 2Your team, 3Look, 4AI access, 5Connectors, 6Notifications, input, not setIC - EngineerEM - Engineering ManagerPM - Product ManagerTPM - Program Manager, Primary time zone: not set, Use this browser's: Europe/Berlin, Open profile settings |
| `/` | tablet | ok |
| `/bookmarks` | tablet | targets < 44px: Address of the new bookmark, Add bookmark, Folder name, New folder |
| `/contracts` | tablet | spacing off scale: 15px; targets < 44px: Discover, Zoom In, Zoom Out, Fit View |
| `/doctor` | tablet | targets < 44px: Run again |
| `/graph` | tablet | targets < 44px: Copy the command hz graph, Run in terminal: hz graph |
| `/heinzel` | tablet | targets < 44px: Create a personal Heinzel, Copy the command hz heinzel new my-first-heinzel, Run in terminal: hz heinzel new my-first-heinzel, Copy the command hz heinzel playbooks, Run in terminal: hz heinzel playbooks |
| `/inventory/assets` | tablet | targets < 44px: Find candidates, Choose a Heinzel |
| `/inventory/types` | tablet | ok |
| `/notifications` | tablet | ok |
| `/org` | tablet | ok |
| `/profile` | tablet | targets < 44px: Edit Handle, currently mira, Edit Role, currently not set, Edit Team, currently not set, Edit Time zone, currently not set, Edit Working hours, currently 09-18, Edit GitHub login, currently not set, Edit Coding agent, currently not set, Edit Name, currently Mira Example |
| `/settings` | tablet | ok |
| `/team` | tablet | targets < 44px: Copy the command hz team join <url>, Run in terminal: hz team join <url>, Copy the command hz team new <name> --github <owner>/<name>, Run in terminal: hz team new <name> --github <owner>/<name> |
| `(shell)` | phone | targets < 44px: Expand navigation, Today, Notifications, Search, Heinzelmännchen, Team graph, Team roster, Choose a soundscape, Switch between light and dark, Mira Example, Open a terminal, Open calendar, Refresh, Chat with your Heinzelmännchen, Page, Chat, v0.9.58, Updates available, off, 0 Heinzelmännchen, off, System health, warning, Calendar: Calendar not connected, error, Background service not installed, off, input, not setIC - EngineerEM - Engineering ManagerPM - Product ManagerTPM - Program Manager, Primary time zone: not set, Use this browser's: Europe/Berlin, Open profile settings |
| `/` | phone | ok |
| `/bookmarks` | phone | targets < 44px: Address of the new bookmark, Add bookmark, Folder name, New folder |
| `/contracts` | phone | spacing off scale: 15px; targets < 44px: Discover, ai-accessclaude-code, System, directoryone-on-ones, System, team-graphhz-graph, System, team-graph-keepergraphsuggested, Suggested contract, team-graph-keeperteam-graph-keeper, Output, Zoom In, Zoom Out |
| `/doctor` | phone | targets < 44px: Run again |
| `/graph` | phone | targets < 44px: Copy the command hz graph, Run in terminal: hz graph |
| `/heinzel` | phone | targets < 44px: Create a personal Heinzel, Copy the command hz heinzel new my-first-heinzel, Run in terminal: hz heinzel new my-first-heinzel, Copy the command hz heinzel playbooks, Run in terminal: hz heinzel playbooks |
| `/inventory/assets` | phone | targets < 44px: Find candidates, Choose a Heinzel |
| `/inventory/types` | phone | ok |
| `/notifications` | phone | ok |
| `/org` | phone | ok |
| `/profile` | phone | targets < 44px: Edit Handle, currently mira, Edit Role, currently not set, Edit Team, currently not set, Edit Time zone, currently not set, Edit Working hours, currently 09-18, Edit GitHub login, currently not set, Edit Coding agent, currently not set, Edit Name, currently Mira Example |
| `/settings` | phone | ok |
| `/team` | phone | targets < 44px: Copy the command hz team join <url>, Run in terminal: hz team join <url>, Copy the command hz team new <name> --github <owner>/<name>, Run in terminal: hz team new <name> --github <owner>/<name> |

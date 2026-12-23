# Check the Chrome import by hand

Heinzel's Mac app can bring sign-ins from Google Chrome into its own built-in browser. Tests can't show three parts of
it: Heinzel's own question, macOS's question for Chrome's key, and the browser's real store. This list does. It takes
under ten minutes once Chrome and Heinzel are installed. A version that changes the import is checked this way before
it ships ([ADR 0189](adr/0189-the-signed-mac-app-reads-chromes-key-and-imports-the-cookies-itself.md)).

You need no account on any website. The only sign-in used here is a made-up one called `proof`.

## Where to do it

Not where your own Chrome is. Take one of these, on a Mac with Apple silicon and macOS 15 or later:

- **Another Mac** on which nobody uses Chrome or Heinzel for real.
- **A new account on your Mac.** Two things matter then:
    - Make it a **Standard** account (System Settings, Users & Groups, Add User). As an administrator you would be
      told that your own Heinzel app is in the way, and the advice given there moves it to the Trash. If you ever read
      `--replace`, stop: you are in the wrong account.
    - **Log out** of your own account (Apple menu, Log Out), don't only switch. Your own Heinzel keeps running
      otherwise, and the new one can't start.

## Prepare

1. Install Google Chrome from its website and open it once.
2. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), the program that installs Heinzel.
3. Open the app Terminal and enter these lines one after the other. Put the version you were asked to check in place
   of `VERSION`, for example `0.9.99rc40`; version 0.9.99rc39 and older ones don't have this import. It must be a
   published version, because only its signed app imports.

    ```sh
    uv tool install heinzel==VERSION
    hz app install --flavor native
    hz app open
    ```

    If Terminal says that it can't find `hz`, enter `uv tool update-shell`, open a new Terminal window and go on
    there.

4. In Chrome, click the round picture at the top right, then **Add**. Continue **without an account** and name the
   profile `Throwaway`. A new Chrome window opens for it. Use only that one from here on.
5. In that window open this address. It gives Chrome the made-up cookie, for one day:

    ```text
    https://httpbin.org/response-headers?Set-Cookie=proof%3Dchrome%3B%20Max-Age%3D86400%3B%20Path%3D%2F%3B%20Secure
    ```

    `httpbin.org` is a public website for such tests that belongs to somebody else. If it doesn't answer, do the check
    later.

6. Open `https://httpbin.org/cookies`. The page must show `"proof": "chrome"`. Then **quit Chrome** with Cmd+Q, so
   that it writes the cookie down.

## Check

**One rule for macOS's question:** go on only if it names both **Heinzel** and **Chrome Safe Storage**. If it names
anything else, such as Python, hz or Terminal, click **Deny**, enter no password, and stop here.

| | Do | You must see |
|---|---|---|
| 1 | In Heinzel open Settings, Browser, and click **Import from Chrome…** Choose `Throwaway`, tick `httpbin.org`, click **Import**. | A small window of Heinzel's own asks "Import Chrome sign-ins for 1 site?" and lists `httpbin.org: 1 cookie`. |
| 2 | Click **Cancel** in it. | Settings says "Nothing was imported". macOS asked nothing. |
| 3 | Wait ten seconds. Import again and click **Import** in Heinzel's window. | macOS asks for a key and names **Heinzel** and **Chrome Safe Storage**. |
| 4 | Click **Deny**. | "Nothing was imported", because macOS did not allow it. |
| 5 | Wait ten seconds. Import again and click **Import**. At macOS's question check the two names, enter the password of this Mac account and click **Allow**. | "Imported 1 cookies for 1 site", and `httpbin.org` in the list. |
| 6 | Open `https://httpbin.org/cookies` in Heinzel's built-in browser. | `"proof": "chrome"`. The sign-in came over. |
| 7 | In Settings, Browser, click **Remove httpbin.org**, then **Remove** in Heinzel's window. | "Removed the cookies imported for httpbin.org". |
| 8 | Load the page of step 6 again. | `"cookies": {}`. It is gone. |

**Stop and report it** if something else happens: a sign-in comes in without Heinzel's window, step 6 or 8 shows
something else, or a window shows a cookie's value. Note the version (`hz --version`), the version of macOS and the
exact words you saw. If Heinzel says that only the released, signed app imports, the wrong app is open: go back to
step 3 of Prepare.

If a newer version is out already, you can check one more thing: do step 5 with **Always Allow**, update with
`hz system update`, and import again. macOS must not ask any more.

## Clean up

1. Quit Heinzel with Cmd+Q. In Terminal: `hz app uninstall`, then `hz system uninstall`. The second one stops what
   Heinzel started. Removing it with uv alone would leave that running.
2. In Chrome, click the round picture, open the profile settings and delete the profile `Throwaway`.
3. Only if you clicked **Always Allow**: open Keychain Access, choose the login keychain, open "Chrome Safe Storage",
   then Access Control, and remove Heinzel from the list.
4. If you made an account for this, log out of it, log in to your own and delete it under Users & Groups together with
   its home folder. That takes everything away, also Chrome's data and uv. On another Mac, Chrome and uv stay until
   you remove them yourself.

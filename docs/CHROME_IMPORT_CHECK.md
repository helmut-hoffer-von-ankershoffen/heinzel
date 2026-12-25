# Check the Chrome import by hand

Heinzel's Mac app can bring sign-ins from Google Chrome into its own built-in browser. Tests can't show four parts of
it: Heinzel's own questions in their real windows, macOS keeping Heinzel out of Chrome's data until you allow it, macOS's
question for Chrome's key, and the browser's real store. This list does. It takes about twenty minutes once Chrome and Heinzel are installed. A version that changes the import is checked this way before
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
   of `VERSION`; version 0.9.99rc41 and older ones don't have this import. It must be a published version, because only
   its signed app imports.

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

## Check who decides about Chrome's data

Two have to say yes before any site is shown: you in Heinzel's own window, on every version of macOS, and from macOS 27 on
also macOS, which keeps every app out of Chrome's data until you allow it. Do this part first, because macOS's part can be
seen only once per Mac account. On macOS 15 and 26 macOS may not step in here: the sites then come at once in step C, and
you skip steps D to F. Note which of the two you saw.

| | Do | You must see |
|---|---|---|
| A | In Heinzel open Settings, Browser. Wait a minute, go to another page and come back. | "No Chrome sign-ins imported". Nothing from macOS: no question and no notice. |
| B | Click **Import from Chrome…** | A window of Heinzel's own asks **"Show the sites Chrome has sign-ins for?"** Nothing from macOS yet, and no site in Settings. Click **Cancel**. Settings then says "Nothing was shown: you did not allow it in the Heinzel Mac app's window." |
| C | Wait ten seconds, click **Try again**, then **Show** in Heinzel's window. | macOS shows the notice "Data Access Blocked", or asks whether Heinzel may access Chrome's data. It must name **Heinzel** or **Heinzelmännchen**, not Python or hz. If it asks, click **Don't Allow**. |
| D | Look at the import window in Heinzel. | "macOS keeps Heinzel out of Chrome's data: allow it in System Settings, Privacy & Security, Files & Folders, then try again." No sites. Settings doesn't say "Not available on this computer". |
| E | Click **Try again** without changing anything. | The same sentence again. Heinzel's window doesn't come back within five minutes of your click on Show; after that it asks once more. |
| F | Open System Settings, Privacy & Security, Files & Folders. Find Heinzel or Heinzelmännchen, turn its switch for Chrome's data on, go back and click **Try again**. If macOS wants Heinzel to quit first, let it, open it again, click **Import from Chrome…** and then **Show**. | The profiles, with `Throwaway` among them. Above the sites Settings says that Heinzel can now read all of Chrome's data until you switch it off again. |

Note the exact words of macOS and the name in the list. If Heinzel is not in the list after step C, **stop and report
it**: then nobody can allow it.

Then check that one press serves only the one who asked. Leave the import window with the profiles open and use Terminal:

| | Enter in Terminal | You must see |
|---|---|---|
| G | `hz ui browser cookie profiles` | Heinzel's window comes up again. Click **Cancel**: Terminal shows no profile. |
| H | The same after ten seconds | Heinzel's window. Click **Show**: Terminal lists the profiles. |
| I | `hz ui browser cookie profiles \| cat` | A refusal in Terminal, and no window. |

**Stop and report it** if Terminal shows a profile or a site without your click on Show.

While Heinzel looks and after it, no copy of Chrome's data may be on the disk. In Terminal
`ls "$TMPDIR" | grep chrome-cookies` must print nothing.

## Check the import

**One rule for macOS's question about the key:** go on only if it names both **Heinzel** and **Chrome Safe Storage**. If it names
anything else, such as Python, hz or Terminal, click **Deny**, enter no password, and stop here.

| | Do | You must see |
|---|---|---|
| 1 | In Heinzel open Settings, Browser, click **Import from Chrome…** and then **Show** in Heinzel's window. Choose `Throwaway`, tick `httpbin.org`, click **Import**. | A small window of Heinzel's own asks "Import Chrome sign-ins for 1 site?" and lists `httpbin.org: 1 cookie`. |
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

1. If you turned Heinzel on in System Settings, Privacy & Security, Files & Folders, turn it off there. Until you do,
   macOS lets Heinzel read all of Chrome's data in this account.
2. Quit Heinzel with Cmd+Q. In Terminal: `hz app uninstall`, then `hz system uninstall`. The second one stops what
   Heinzel started. Removing it with uv alone would leave that running.
3. In Chrome, click the round picture, open the profile settings and delete the profile `Throwaway`.
4. Only if you clicked **Always Allow**: open Keychain Access, choose the login keychain, open "Chrome Safe Storage",
   then Access Control, and remove Heinzel from the list.
5. If you made an account for this, log out of it, log in to your own and delete it under Users & Groups together with
   its home folder. That takes everything away, also Chrome's data and uv. On another Mac, Chrome and uv stay until
   you remove them yourself.

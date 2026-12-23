# Check the Chrome import by hand

Tests can't show Heinzel's own dialog, macOS's question for Chrome's key and the real cookie store of the built-in
browser. This list does, in under ten minutes. Do it once for a candidate that changes the import, before it ships
([ADR 0189](adr/0189-the-signed-mac-app-reads-chromes-key-and-imports-the-cookies-itself.md)).

## Before you start (3 minutes)

Use **another Mac, or a new user account** on one: System Settings, Users & Groups, Add User. Your own Chrome, its
sign-ins and its key then stay out of it. No account on any website is needed.

1. Install Google Chrome and open it once. Install [uv](https://docs.astral.sh/uv/), then in Terminal Heinzel's candidate
   and its Mac app, with the version you check in place of `VERSION`:

    ```sh
    uv tool install heinzel==VERSION
    hz app install --flavor native
    hz app open
    ```

2. In Chrome, open the profile menu at the top right, choose **Add**, continue **without an account** and name the profile
   `Throwaway`.
3. In that profile open this address. It gives Chrome one made-up cookie, `proof`, for one day:

    ```text
    https://httpbin.org/response-headers?Set-Cookie=proof%3Dchrome%3B%20Max-Age%3D86400%3B%20Path%3D%2F%3B%20Secure
    ```

4. Open `https://httpbin.org/cookies` there. You see `"proof": "chrome"`. **Quit Chrome** with Cmd+Q, so that it writes the
   cookie down.

## The check (5 minutes)

| Do | You must see |
|---|---|
| 1. In Heinzel: Settings, Browser, **Import from Chrome…** Choose `Throwaway`, tick `httpbin.org`, **Import**. | A window of Heinzel's own: "Import Chrome sign-ins for 1 site?", with `httpbin.org: 1 cookie`. **Cancel** is the default. |
| 2. Click **Cancel**. | "Nothing was imported". macOS asked nothing. |
| 3. Wait ten seconds, import again and click **Import** in that window. | macOS asks for "Chrome Safe Storage" and **names Heinzel**. Not Python, not hz, not Terminal. |
| 4. Click **Deny**. | "Nothing was imported", and that macOS did not allow reading Chrome's key. |
| 5. Wait ten seconds, import again, click **Import**, then **Allow** at macOS, with this account's password. | "Imported 1 cookies for 1 site", and `httpbin.org` in the list. |
| 6. Open `https://httpbin.org/cookies` in Heinzel's built-in browser. | `"proof": "chrome"`: the sign-in came over. |
| 7. In Settings, Browser: **Remove httpbin.org**, and **Remove** in Heinzel's window. | "Removed the cookies imported for httpbin.org". |
| 8. Load the page from step 6 again. | `"cookies": {}`: it is gone. |

**Stop and report it** if macOS names another program, if a cookie comes in without Heinzel's window, if step 6 or 8 shows
something else, or if a window shows a cookie's value. Write down the version, the macOS version and the name in macOS's
question.

With a few minutes more: do step 5 with **Always Allow**, update the app with `hz app update` and import again. macOS must
not ask any more.

## Undo it (1 minute)

1. In Chrome's profile menu, delete the profile `Throwaway`.
2. If you chose **Always Allow**: open Keychain Access, login, "Chrome Safe Storage", Access Control, and remove Heinzel.
3. If you made a user account for this, delete it in Users & Groups together with its home folder. Else remove the app with
   `hz app uninstall` and hz with `uv tool uninstall heinzel`.

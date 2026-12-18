# Putting MGoClean on the Chrome Web Store

Everything Google asks for, ready to paste. Rebuild first (`node build.js` in `mgoclean/`) so the zip matches the script.

## 1. Sign up (one time)

1. Go to https://chrome.google.com/webstore/devconsole and sign in with your Google account.
2. Accept the developer agreement and pay the one-time **$5** registration fee.
3. Google asks you to verify your email address before you can publish. Do that.

## 2. Upload

1. Click **New item** and upload `mgoclean/mgoclean-extension.zip`.

## 3. Store listing tab

**Description:**

> MGoClean redraws mgoblog.com as a plain, readable message board page.
>
> • Posts in one clean column, without sidebars, ad slots or clutter
> • Comments as nested threads, with [–] to fold any thread and a button to fold them all
> • The front page, diaries and the board as simple lists of links
> • Bigger or smaller text, and Light, Dark or Go Blue themes
> • "Original" in the top bar shows the normal page whenever you want it
>
> You stay on the real MGoBlog, logged in as yourself, so commenting and voting work as usual. MGoClean only changes how pages look on your own screen. It collects nothing and sends nothing anywhere.
>
> MGoClean is an independent project made by a reader. It is not made by or affiliated with MGoBlog.

- **Category:** Productivity → Tools (or "Accessibility", either is fine)
- **Language:** English
- **Store icon (128×128):** `extension/icons/icon128.png`
- **Screenshots (1280×800):** `extension/store/screenshot-front.png`, `extension/store/screenshot-post.png`
- **Homepage URL:** https://nccoston.github.io/nccoston/mgoclean/
- **Support URL:** https://github.com/nccoston/nccoston/issues (optional)

## 4. Privacy tab

- **Single purpose:** "Restyles mgoblog.com pages into a simple, readable layout."
- **Permissions:** none are requested. The only access is the content script on `https://mgoblog.com/*` and `https://www.mgoblog.com/*`.
  - Host permission justification: "The extension only runs on mgoblog.com, to change how its pages look."
- **Remote code:** No, I am not using remote code. (Everything runs from `mgoclean.js` inside the package.)
- **Data usage:** check none of the boxes. Then tick all three certifications (no selling data, no unrelated use, no creditworthiness use).
- **Privacy policy URL:** https://nccoston.github.io/nccoston/mgoclean/#privacy (the setup page says it collects nothing). If Google insists on a separate page, point it at the same address.

## 5. Distribution tab

- **Visibility:** Public, or Unlisted if you'd rather only people with the link can find it.
- **Regions:** all.

## 6. Submit

Click **Submit for review**. Reviews usually take a few days. Google may email you questions; the answers above cover the usual ones.

## Updating it later

1. Bump `@version` in `mgoblog-clean.user.js`.
2. Run `node build.js`.
3. In the developer dashboard, open MGoClean → **Package** → **Upload new package** and submit. Installed copies update themselves after it's approved.

The name "MGoBlog" appears in the description only to say which site it works on. Don't use MGoBlog's logo or artwork in the listing.

# MGoClean

Redraws [mgoblog.com](https://mgoblog.com) in your browser as a plain message board page, in the look of the
Victors board: white page, Verdana, blue links, threads as nested bullets. The content stays exactly where it was;
the sidebars, banner slots and stacked chrome go.

![Before and after, on a test page built to look like the site](before-after.png)

## Three ways to use it

- **Bookmarklet (nothing to install):** open the [setup page](https://nccoston.github.io/nccoston/mgoclean/) and drag the
  button to your bookmarks bar, or follow the steps there for iPhone and Android. Tap it on any MGoBlog page. The
  bookmark fetches `mgoclean.js` from GitHub Pages each time, so pushed fixes reach everyone within the hour; a backup
  bookmark with the whole script inside is on the setup page too.
- **Userscript (turns on by itself):** the steps below.
- **Chrome extension (turns on by itself):** `extension/` holds it, zipped as `mgoclean-extension.zip`. Until it is on
  the Chrome Web Store, load it from chrome://extensions with Developer mode and **Load unpacked**.
  `extension/STORE.md` has the store listing text, privacy answers and submission steps.

The bookmarklet is built from the userscript: after changing `mgoblog-clean.user.js` or `setup.src.html`, run
`npm i terser` once, then `node mgoclean/build.js`, which rewrites `mgoclean.js`, `bookmarklet.txt`, `index.html` and the extension and its zip.

## Headlines page

`headlines/` is a small Render service that lists MGoBlog's latest posts from its RSS feed in the same look,
for anyone who wants the headlines without the bookmark. See `headlines/README.md`.

## Install the userscript

1. Install a userscript manager: [Tampermonkey](https://www.tampermonkey.net/) (Chrome, Edge, Safari, Firefox)
   or [Violentmonkey](https://violentmonkey.github.io/). On iPhone, the [Userscripts](https://apps.apple.com/app/userscripts/id1463298887)
   Safari extension works.
2. Open **[mgoblog-clean.user.js](https://raw.githubusercontent.com/nccoston/nccoston/master/mgoclean/mgoblog-clean.user.js)**
   and click Install. In Chrome, Tampermonkey also needs **Allow User Scripts** turned on: chrome://extensions,
   Details under Tampermonkey.
3. Load mgoblog.com.

## What you get

- **Posts**: the title, "Posted on ... by ...", the text in 13px Verdana, tags underneath.
- **Game charts and stat tables**: ruled like the board's tables; wide ones scroll sideways. Cell colours are
  kept, with text that stays readable on them in the dark themes.
- **Comments**: nested bullets (disc, circle, square), each with the author, time and score, a `[–]` to fold
  that thread, *Fold all replies* for the page, and NEW on unread ones. Reply and vote links are the site's own,
  so they still work, and so does the comment form.
- **Front page, lists and the board**: one bullet per post or topic, "- By Name *date* [N comments]".
- **Header**: a centred MGoBlog title, the site's own links in a `||` row, then Home, search, Smaller, Bigger,
  Theme (Auto, Light, Dark, Go Blue) and **Original**, which shows the untouched site.

## How it works, and its limits

The script hides the page before it paints, finds what kind of page it is, moves the real content into the new
layout and parks everything else out of sight. Nothing is copied or re-fetched, so being logged in, replying
and voting behave as before. It looks for Drupal's usual markup first and falls back to finding the densest
block of text; on a page it can't read, it leaves the site alone.

The front page is read from a saved copy of the real one (posts in the primary and secondary article lists,
then the sidebar's Diaries and Message Board lists). Post pages were built and tested against pages made to look
like MGoBlog's markup, because mgoblog.com blocks automated requests. If a page on the real site comes out wrong, hit **Original**, note the URL, and it can be tuned.

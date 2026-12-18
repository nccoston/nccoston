# MGoBlog, Clean

A userscript that redraws [mgoblog.com](https://mgoblog.com) in your browser as one readable column. The
content stays exactly where it was; the sidebars, banner slots, ten-pixel Verdana and stacked chrome go.

![Before and after, on a test page built to look like the site](before-after.png)

## Two ways to use it

- **Bookmarklet (nothing to install):** open the [setup page](https://nccoston.github.io/nccoston/mgoclean/) and drag the
  button to your bookmarks bar, or follow the steps there for iPhone and Android. Tap it on any MGoBlog page.
- **Userscript (turns on by itself):** the steps below.

The bookmarklet is built from the userscript: after changing `mgoblog-clean.user.js` or `setup.src.html`, run
`npm i terser` once, then `node mgoclean/build.js`, which rewrites `bookmarklet.txt` and `index.html`.

## Install the userscript

1. Install a userscript manager: [Tampermonkey](https://www.tampermonkey.net/) (Chrome, Edge, Safari, Firefox)
   or [Violentmonkey](https://violentmonkey.github.io/). On iPhone, the [Userscripts](https://apps.apple.com/app/userscripts/id1463298887)
   Safari extension works.
2. Open **[mgoblog-clean.user.js](https://raw.githubusercontent.com/nccoston/nccoston/master/mgoclean/mgoblog-clean.user.js)**
   and click Install.
3. Load mgoblog.com.

## What you get

- **Posts**: one 700px column, 19px serif text, headline and byline you can see, tags as chips.
- **UFR charts and stat tables**: tidy rows with tabular numbers; wide ones scroll sideways instead of breaking
  the page. Cell colours are kept, with text that stays readable on them in dark mode.
- **Comments**: threaded with guide lines, a fold button on every comment and *Fold replies* for the whole
  page, the score next to the name, new comments tagged, and links to a comment land on it highlighted.
  Reply and vote links are the site's own, so they still work, and so does the comment form.
- **Front page and lists**: headline, author, comment count, a thumbnail and two lines of each post.
- **The board**: topics as a clean list with pinned and unread markers, replies and last post underneath.
- **Header**: the site's own nav links and search, plus A− / A+ for text size, Auto / Light / Dark, and
  **Original**, which shows the untouched site for that tab (a *Clean view* button brings it back).

## How it works, and its limits

The script hides the page before it paints, finds what kind of page it is, moves the real content into the new
layout and parks everything else out of sight. Nothing is copied or re-fetched, so being logged in, replying
and voting behave as before. It looks for Drupal's usual markup first and falls back to finding the densest
block of text; on a page it can't read, it leaves the site alone.

It was built and tested against pages made to look like MGoBlog's markup, because mgoblog.com blocks automated
requests. If a page on the real site comes out wrong, hit **Original**, note the URL, and it can be tuned.

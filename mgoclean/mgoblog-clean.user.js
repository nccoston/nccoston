// ==UserScript==
// @name         MGoClean
// @namespace    https://github.com/nccoston/nccoston/tree/master/mgoclean
// @version      1.1.0
// @description  Redraws mgoblog.com as a plain message board page: threads as nested bullets, no sidebars or clutter. Not made by MGoBlog.
// @match        https://mgoblog.com/*
// @match        https://www.mgoblog.com/*
// @run-at       document-start
// @grant        none
// @downloadURL  https://raw.githubusercontent.com/nccoston/nccoston/master/mgoclean/mgoblog-clean.user.js
// @updateURL    https://raw.githubusercontent.com/nccoston/nccoston/master/mgoclean/mgoblog-clean.user.js
// ==/UserScript==

/*
 * How it works
 * ------------
 * At document-start the page is hidden so the old layout never flashes.
 * At DOMContentLoaded (before the site's own scripts run their ready
 * handlers) the script finds what the page is (a post, a list of posts,
 * a board table, or anything else), moves the real content nodes into a
 * fresh single-column layout and hides the rest. Nodes are moved, not
 * copied, so forms, reply links and vote buttons keep working.
 *
 * It looks for Drupal's usual classes first (.node, .field-name-body,
 * .comment, .indented ...) and falls back to finding the densest block of
 * text when they are missing. If nothing usable is found, the page is
 * left as it was. The "Original" button shows the untouched page for
 * this tab; "Clean" brings the layout back.
 */
(function () {
  'use strict';

  // The bookmarklet build swaps this for 'bookmarklet'.
  var MODE = 'userscript';
  var OFF_KEY = 'mgc-off';
  var PREF_KEY = 'mgc-prefs';
  var doc = document;

  var prefs = loadPrefs();

  if (MODE === 'bookmarklet') {
    if (!/(^|\.)mgoblog\.com$/.test(location.hostname)) {
      alert('MGoClean works on mgoblog.com. Open a page there, then tap this bookmark again.');
      return;
    }
    if (doc.getElementById('mgc-root')) { window.scrollTo(0, 0); return; }
  } else if (sessionStorage.getItem(OFF_KEY) === '1') {
    onReady(addRestoreButton);
    return;
  }

  // Hide the page until the clean layout is ready; never for more than 4s.
  var cloaked = false;
  function cloak() {
    var r = doc.documentElement;
    if (!r || cloaked) return !!r;
    var st = doc.createElement('style');
    st.textContent = 'html.mgc-loading body{visibility:hidden!important}';
    (doc.head || r).appendChild(st);
    r.classList.add('mgc-loading');
    cloaked = true;
    return true;
  }
  if (!cloak()) {
    // Some managers run us before <html> exists.
    var mo = new MutationObserver(function () { if (cloak()) mo.disconnect(); });
    mo.observe(doc, { childList: true });
  }
  var failsafe = setTimeout(uncloak, 4000);

  onReady(function () {
    try {
      build();
    } catch (err) {
      console.error('[MGoClean] left the page as it was:', err);
    }
    clearTimeout(failsafe);
    uncloak();
  });

  function uncloak() { if (doc.documentElement) doc.documentElement.classList.remove('mgc-loading'); }

  function onReady(fn) {
    if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', fn, { once: true });
    else setTimeout(fn, 0); // let the rest of this file finish defining things first
  }

  // ---------------------------------------------------------------- helpers

  function $(sel, ctx) { return (ctx || doc).querySelector(sel); }
  function $$(sel, ctx) { return Array.prototype.slice.call((ctx || doc).querySelectorAll(sel)); }
  function first(ctx, sels) {
    for (var i = 0; i < sels.length; i++) {
      var el = $(sels[i], ctx);
      if (el) return el;
    }
    return null;
  }
  function text(el) { return el ? el.textContent.replace(/\s+/g, ' ').trim() : ''; }
  function h(tag, attrs, kids) {
    var el = doc.createElement(tag);
    if (attrs) Object.keys(attrs).forEach(function (k) {
      if (k === 'class') el.className = attrs[k];
      else if (k === 'text') el.textContent = attrs[k];
      else if (k.slice(0, 2) === 'on') el.addEventListener(k.slice(2), attrs[k]);
      else el.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (k) { if (k) el.appendChild(typeof k === 'string' ? doc.createTextNode(k) : k); });
    return el;
  }
  function loadPrefs() {
    try { return Object.assign({ theme: 'auto', size: 0 }, JSON.parse(localStorage.getItem(PREF_KEY) || '{}')); }
    catch (e) { return { theme: 'auto', size: 0 }; }
  }
  function savePrefs() { localStorage.setItem(PREF_KEY, JSON.stringify(prefs)); }
  function cleanTitle(s) { return s.replace(/\s*[|\-–—]\s*mgoblog\s*$/i, '').trim(); }
  function isVisibleish(el) { return !el.closest('[hidden], [aria-hidden="true"], .element-invisible, .visually-hidden, script, style, noscript'); }

  // ------------------------------------------------------------- page parts

  var MAIN_SELECTORS = [
    'main', '[role="main"]', '#main-content', '.region-content', '#content-area',
    '#content .content', '#content', '#main', '.main-content', '.l-content'
  ];

  // Containers that are never content.
  var CHROME = 'header, footer, nav, aside, .sidebar, [class*="sidebar"], .region-sidebar-first, .region-sidebar-second, ' +
    '#sidebar, #header, #footer, .ad, .ads, [class*="advert"], [id*="google_ads"], [class*="dfp"], [class*="taboola"], ' +
    '[class*="outbrain"], .block-ad, script, style, noscript, iframe[src*="doubleclick"]';

  function findMain() {
    for (var i = 0; i < MAIN_SELECTORS.length; i++) {
      var cand = $$(MAIN_SELECTORS[i]).filter(function (el) { return text(el).length > 200; });
      if (cand.length) return cand[0];
    }
    return densestBlock(doc.body);
  }

  // Readability-lite: the element whose own paragraphs hold the most text
  // that isn't links.
  function densestBlock(scope) {
    var best = null, bestScore = 0;
    $$('div, article, section, td', scope).forEach(function (el) {
      if (el.closest(CHROME)) return;
      var paras = $$(':scope > p, :scope > div > p, :scope > blockquote', el);
      if (!paras.length) return;
      var t = paras.reduce(function (n, p) { return n + text(p).length; }, 0);
      var linkText = $$('a', el).reduce(function (n, a) { return n + text(a).length; }, 0);
      var all = text(el).length || 1;
      var score = t * (1 - Math.min(linkText / all, 0.9));
      if (score > bestScore) { bestScore = score; best = el; }
    });
    return best;
  }

  function findFullNode(main) {
    var nodes = $$('article.node, .node, article[class*="node--"], article[about*="/"]', main).filter(function (n) {
      if (n.closest('.comment, #comments')) return false;
      var c = n.className || '';
      return !/teaser|view-mode-(?!full)/.test(c) && !n.parentElement.closest('.node');
    });
    var full = nodes.filter(function (n) { return /full|node-page|view-mode-full/.test(n.className); });
    if (full.length === 1) return full[0];
    if (nodes.length === 1) return nodes[0];
    // A page whose body class says it's a single node.
    if (/\bpage-node-\d+|\bpage-node\b(?!-)|path-node\b/.test(doc.body.className) && nodes.length) return nodes[0];
    return null;
  }

  function findTeasers(main) {
    var t = $$('.node-teaser, .node--view-mode-teaser, article[class*="teaser"]', main);
    if (t.length >= 2) return t;
    t = $$('.views-row', main).filter(function (r) { return $('h2 a, h3 a, .views-field-title a, .title-wrapper a', r) && !r.parentElement.closest('.views-row'); });
    if (t.length >= 3) return t;
    t = $$('article, .node', main).filter(function (n) {
      return !n.parentElement.closest('article, .node') && $('h2 a, h3 a', n);
    });
    return t.length >= 2 ? t : [];
  }

  function findTable(main) {
    return $$('table', main).filter(function (tb) {
      return !tb.closest('.node, article') && $$('tbody tr', tb).filter(function (r) { return $('a', r); }).length >= 3;
    })[0] || null;
  }
  // ------------------------------------------------------------------ build

  function build() {
    // Another copy (Tampermonkey and the extension both installed) got here first.
    if (doc.getElementById('mgc-root')) return;
    var main = findMain();
    if (!main || text(main).length < 80) return; // nothing we can trust: leave it alone

    var node = findFullNode(main);
    var teasers = findTeasers(main).filter(function (t) { return !node || !node.contains(t); });
    // A short "node" sitting above a list of posts is a page header, not an article
    // (a front page titled "Home", for one). Prefer the list then.
    if (node && teasers.length >= 3 && (location.pathname === '/' || postText(node).length < 600)) node = null;
    // An "article" with next to nothing in it is a page heading; the content is around it.
    if (node && postText(node).length < 300 && !first(doc, ['#comments', '.comment-wrapper', 'form.comment-form'])) node = null;
    if (node) teasers = [];
    var table = node || teasers.length ? null : findTable(main);

    var shell = makeShell();
    var col = shell.col;

    var messages = $$('.messages, .alert, [role="alert"], .status-message').filter(isVisibleish);
    messages.forEach(function (m) { col.appendChild(h('div', { class: 'mgc-flash' }, [m])); });

    if (node) renderPost(node, main, col);
    else if (teasers.length) renderList(teasers, main, col);
    else if (table) renderTable(table, main, col);
    else renderGeneric(main, col);

    // Park everything the site had; keep it in the document so its scripts
    // still find what they look for.
    var parked = h('div', { id: 'mgc-parked', hidden: '' });
    Array.prototype.slice.call(doc.body.childNodes).forEach(function (n) { parked.appendChild(n); });
    doc.body.appendChild(parked);
    doc.body.appendChild(shell.root);

    injectStyles();
    applyPrefs();
    tidy(col);
    doc.body.classList.add('mgc-on');

    if (location.hash.length > 1) {
      var target = doc.getElementById(decodeURIComponent(location.hash.slice(1)));
      if (target) setTimeout(function () { target.scrollIntoView({ block: 'start' }); target.classList.add('mgc-target'); }, 30);
    }
  }

  function postText(node) {
    var body = first(node, ['.field-name-body', '.field--name-body', '.node-body', '[property="content:encoded"]']);
    return text(body || node);
  }

  // ------------------------------------------------------------------ shell
  // The look follows the Victors board: white page, Verdana 13px, plain blue
  // links, a centred title over a || row of links, threads as nested bullets.

  var NAV_WORDS = /^(mgo)?(board|forum|diaries|diary|podcast|mgopodcast|football|hockey|basketball|recruiting|about|subscribe|premium|log ?in|log ?out|sign ?in|register|my account|account|profile|inbox|messages|new posts|tracker|recent)$/i;
  var THEMES = ['auto', 'light', 'dark', 'goblue'];
  var THEME_NAMES = { auto: 'Auto', light: 'Light', dark: 'Dark', goblue: 'Go Blue' };

  function makeShell() {
    var root = h('div', { id: 'mgc-root' });
    var head = h('header', { class: 'mgc-head' });
    head.appendChild(h('h1', { class: 'board-title' }, [h('a', { href: '/', text: 'MGoBlog' })]));

    var links = h('p', { class: 'links-row' });
    var seen = {};
    $$('a[href]').forEach(function (a) {
      var t = text(a);
      if (!t || t.length > 24 || !NAV_WORDS.test(t) || a.closest('.node, .comment, #comments, article')) return;
      var key = t.toLowerCase().replace(/\s/g, '');
      if (seen[key]) return;
      seen[key] = 1;
      if (links.childNodes.length) links.appendChild(doc.createTextNode(' || '));
      links.appendChild(h('a', { href: a.href, text: t }));
    });
    if (!seen.login && $('form#user-login-form, form.user-login-form')) {
      if (links.childNodes.length) links.appendChild(doc.createTextNode(' || '));
      links.appendChild(h('a', { href: '/user/login?destination=' + encodeURIComponent(location.pathname), text: 'Log in' }));
    }
    if (links.childNodes.length) head.appendChild(links);

    var nav = h('p', { class: 'nav-row' });
    nav.appendChild(h('a', { href: '/', text: 'Home' }));
    var search = first(doc, ['form[action*="search"]', 'form#search-block-form', 'form.search-form', 'form[role="search"]']);
    if (search && !search.closest('.node, #comments')) {
      var q = $('input[type="search"], input[type="text"]', search);
      if (q) {
        q.setAttribute('placeholder', 'Search');
        q.removeAttribute('size');
        search.classList.add('mgc-search');
        search.removeAttribute('style');
        $$('[style]', search).forEach(function (el) { el.removeAttribute('style'); });
        nav.appendChild(doc.createTextNode(' | '));
        nav.appendChild(search);
      }
    }
    function link(label, title, fn) {
      nav.appendChild(h('span', { class: 'nb' }, [' | ', h('button', { type: 'button', class: 'mgc-link', title: title, text: label, onclick: fn })]));
      return nav.lastChild.lastChild;
    }
    link('Smaller', 'Smaller text', function () { prefs.size = Math.max(0, prefs.size - 1); savePrefs(); applyPrefs(); });
    link('Bigger', 'Bigger text', function () { prefs.size = Math.min(2, prefs.size + 1); savePrefs(); applyPrefs(); });
    link('Theme', 'Auto follows your system; Go Blue is maize on blue', function () {
      prefs.theme = THEMES[(THEMES.indexOf(prefs.theme) + 1) % THEMES.length];
      savePrefs(); applyPrefs();
    }).classList.add('mgc-theme');
    link('Original', 'Show the site as it was', showOriginal);
    head.appendChild(nav);
    root.appendChild(head);

    var col = h('main', { class: 'mgc-col' });
    root.appendChild(col);

    root.appendChild(h('p', { class: 'mgc-footer' }, [
      'MGoClean · not made by MGoBlog · ',
      h('button', { type: 'button', class: 'mgc-link', text: 'Original page', onclick: showOriginal })
    ]));
    return { root: root, col: col };
  }

  function showOriginal() {
    if (MODE !== 'bookmarklet') sessionStorage.setItem(OFF_KEY, '1');
    location.reload();
  }

  function applyPrefs() {
    var r = doc.getElementById('mgc-root');
    if (!r) return;
    if (THEMES.indexOf(prefs.theme) < 0) prefs.theme = 'auto';
    prefs.size = Math.max(0, Math.min(2, prefs.size | 0));
    r.setAttribute('data-theme', prefs.theme);
    r.setAttribute('data-size', prefs.size);
    var b = $('.mgc-theme', r);
    if (b) b.textContent = 'Theme: ' + THEME_NAMES[prefs.theme];
  }

  function addRestoreButton() {
    if (doc.getElementById('mgc-restore')) return;
    var b = doc.createElement('button');
    b.id = 'mgc-restore';
    b.textContent = 'Clean view';
    b.setAttribute('style', 'position:fixed;right:12px;bottom:12px;z-index:2147483647;font:bold 13px Verdana,Geneva,sans-serif;' +
      'padding:4px 12px;border-radius:3px;border:1px solid #ffcb05;background:#00274c;color:#ffcb05;cursor:pointer');
    b.onclick = function () { sessionStorage.removeItem(OFF_KEY); location.reload(); };
    doc.body.appendChild(b);
  }

  // ------------------------------------------------------------------- post

  function renderPost(node, main, col) {
    var box = h('article', { class: 'message-box' });

    var titleEl = first(node, ['h1', '.node-title', 'h2.title', 'header h2', 'h2']) || first(main, ['h1.page-title', 'h1#page-title', 'h1']) || $('h1');
    var title = titleEl ? text(titleEl) : cleanTitle((($('meta[property="og:title"]') || {}).content) || doc.title);
    box.appendChild(h('h2', { text: title }));

    var who = byline(node);
    if (who.author || who.when) {
      var line = h('p', { class: 'byline' });
      if (who.when) line.appendChild(doc.createTextNode('Posted on ' + who.when + (who.author ? ' by ' : '')));
      else if (who.author) line.appendChild(doc.createTextNode('By '));
      if (who.author) line.appendChild(h('b', null, [h('a', { href: who.author.href || '#', text: text(who.author) })]));
      box.appendChild(line);
    }

    var vote = first(node, ['.rate-widget', '.vud-widget', '[class*="vote-widget"]', '.plus1-widget']);

    var body = first(node, ['.field-name-body', '.field--name-body', '.node-body', '.body', '[property="content:encoded"]', '.content .field-item', '.node-content', '.content']);
    if (!body) body = densestBlock(node) || node;
    var bodyWrap = h('div', { class: 'message-body mgc-prose' });
    moveChildren(body, bodyWrap);
    box.appendChild(bodyWrap);

    var tags = uniqueLinks($$('a[href*="/taxonomy/term/"], a[href*="/tags/"], .field-name-field-tags a, .field--name-field-tags a, .tags a', node));
    if (tags.length) {
      var tl = h('p', { class: 'byline' }, ['Tags: ']);
      tags.forEach(function (a, i) { if (i) tl.appendChild(doc.createTextNode(', ')); tl.appendChild(h('a', { href: a.href, text: text(a) })); });
      box.appendChild(tl);
    }
    if (vote) box.appendChild(h('div', { class: 'mgc-vote' }, [vote]));

    col.appendChild(box);

    var pager = first(main, ['.node-navigation', '.book-navigation', '.pager']);
    if (pager && !pager.closest('#comments')) col.appendChild(h('nav', { class: 'page-row' }, [pager]));

    renderComments(main, col);
  }

  // Author link and a readable date for a post, teaser or row.
  function byline(scope) {
    var sub = first(scope, ['.submitted', '.node-meta', '.meta', '.byline', '[class*="byline"]', '.node__meta', 'footer']);
    var author = first(scope, ['a.username', '.username', '[rel="author"]', '.author a', 'a[href*="/users/"]', 'a[href*="/user/"]']);
    if (author && author.tagName !== 'A') author = $('a', author) || author;
    var time = first(scope, ['time[datetime]', '.date', '.created']);
    var when = time ? (time.getAttribute('datetime') && !text(time) ? fmtDate(time.getAttribute('datetime')) : text(time)) : '';
    if (!when) {
      var pub = scope === doc ? $('meta[property="article:published_time"]') : null;
      if (pub) when = fmtDate(pub.content);
    }
    if (!when && sub) {
      var m = text(sub).match(/(\w+day,?\s+)?[A-Z][a-z]+\.? \d{1,2}(st|nd|rd|th)?,? \d{4}(\s*(at|-|•|\u2022)?\s*\d{1,2}:\d{2}\s*[ap]m)?|\d+ (minutes?|hours?|days?|weeks?|months?|years?) ago|\d{1,2}\/\d{1,2}\/\d{2,4}(\s*-\s*\d{1,2}:\d{2}\s*[ap]m)?/i);
      if (m) when = m[0];
    }
    when = when.replace(/\s*[•\u2022]\s*/g, ', ');
    if (when.length > 60) when = '';
    return { author: author && text(author) ? author : null, when: when };
  }

  function fmtDate(iso) {
    var d = new Date(iso);
    if (isNaN(d)) return iso;
    return d.toLocaleDateString(undefined, { month: 'long', day: 'numeric', year: 'numeric' }) + ', ' +
      d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  }

  function uniqueLinks(list) {
    var seen = {};
    return list.filter(function (a) { var k = a.href; if (!text(a) || seen[k]) return false; seen[k] = 1; return true; });
  }

  // The "- By Name  date" line the board puts after a subject.
  function byLine(who, extra) {
    var s = h('span', { class: 'byline' }, ['- By ']);
    s.appendChild(h('b', { text: who.author ? text(who.author) : 'Anonymous' }));
    if (who.when) { s.appendChild(doc.createTextNode(' ')); s.appendChild(h('i', { text: who.when })); }
    (extra || []).forEach(function (x) { if (x) { s.appendChild(doc.createTextNode(' ')); s.appendChild(x); } });
    return s;
  }

  // --------------------------------------------------------------- comments

  function renderComments(main, col) {
    var box = first(doc, ['#comments', '.comment-wrapper', 'section.comments', '.comments', '[id*="comments"]']);
    var form = first(doc, ['form#comment-form', 'form.comment-form', 'form[id^="comment-form"]', 'form[id*="comment-form"]', 'form[action*="/comment/reply"]']);

    var comments = box ? $$('.comment, article.comment, [id^="comment-"]:not(a):not(form)', box) : [];
    comments = comments.filter(function (c) {
      return !c.matches('form, form *') && !c.parentElement.closest('.comment, article.comment') && !/comment-(body|content|form|wrapper|links|meta)/.test(c.className);
    });
    if (!comments.length && !form) return;

    var sec = h('section', { class: 'mgc-comments', id: 'comments' });
    var head = h('p', { class: 'mgc-comments-head' }, [h('b', { text: comments.length ? 'Comments (' + comments.length + ')' : 'Comments' })]);
    if (comments.length > 3) {
      head.appendChild(doc.createTextNode(' | '));
      head.appendChild(h('button', { type: 'button', class: 'mgc-link', text: 'Fold all replies', onclick: function (e) {
        var folding = /^Fold/.test(e.target.textContent);
        $$('.thread-list > .mgc-c', sec).forEach(function (c) { if ($('.mgc-kids > .mgc-c', c)) setFold(c, folding); });
        e.target.textContent = folding ? 'Unfold all' : 'Fold all replies';
      } }));
    }
    sec.appendChild(head);

    var list = h('ul', { class: 'thread-list' });
    sec.appendChild(list);
    var stack = [{ depth: -1, kids: list }];
    comments.forEach(function (c) {
      var depth = commentDepth(c, box);
      var item = renderComment(c);
      while (stack.length > 1 && stack[stack.length - 1].depth >= depth) stack.pop();
      stack[stack.length - 1].kids.appendChild(item.el);
      stack.push({ depth: depth, kids: item.kids });
    });

    var pager = box && first(box, ['.pager', 'nav.pager', '.pagination']);
    if (pager) sec.appendChild(h('nav', { class: 'page-row' }, [pager]));

    if (form) {
      sec.appendChild(h('p', { class: 'mgc-reply-head' }, [h('b', { text: 'Post a Comment' })]));
      form.classList.add('board-form');
      sec.appendChild(form);
    }
    col.appendChild(sec);
  }

  function setFold(el, on) {
    el.classList.toggle('mgc-folded', on);
    var f = $('.mgc-fold', el);
    if (f) f.textContent = on ? '[+]' : '[–]';
  }

  function commentDepth(c, box) {
    var m = (c.className || '').match(/depth-?(\d+)/);
    if (m) return +m[1];
    var d = 0;
    for (var p = c.parentElement; p && p !== box; p = p.parentElement) {
      if (p.classList.contains('indented') || p.classList.contains('children') || p.classList.contains('comment-children') ||
          p.classList.contains('comment-replies') || p.matches('ul ul, ol ol, ul ol, ol ul')) d++;
    }
    return d;
  }

  function renderComment(c) {
    var anchor = c.id || (c.previousElementSibling && c.previousElementSibling.matches('a[id^="comment-"]') ? c.previousElementSibling.id : '');
    var el = h('li', { class: 'mgc-c' });
    if (anchor) { el.id = anchor; if (c.id) c.removeAttribute('id'); }
    var isNew = /\bnew\b|unread/.test(c.className) || !!$('.new, mark.new, .comment-new', c);

    var author = first(c, ['a.username', '.username', '.comment-author a', '.comment-author', '[rel="author"]', '.author a', 'a[href*="/users/"]', 'a[href*="/user/"]']);
    if (author && author.tagName !== 'A') author = $('a', author) || author;
    var time = first(c, ['time', '.comment-date', '.submitted .date', '.permalink', '.submitted', '.comment-time', '.created']);
    var permalink = first(c, ['a.permalink', 'a[href*="#comment-"]', 'a[href*="/comment/"]']);
    var scoreEl = $$('[class*="point"], [class*="score"], [class*="rating"], [class*="vote-count"], .rate-info', c)
      .filter(function (e) { return /^[+−-]?\d+/.test(text(e)); })[0];
    var score = scoreEl ? text(scoreEl).match(/^[+−-]?\d+/)[0] : '';
    if (scoreEl && !scoreEl.querySelector('a, button, input')) scoreEl.classList.add('mgc-dup');
    var body = first(c, ['.field-name-comment-body', '.field--name-comment-body', '.comment-body', '.comment-content', '.comment__content', '.content']);
    var links = first(c, ['ul.links', '.links', '.comment-links', '.comment__links']);
    var vote = first(c, ['.rate-widget', '.vud-widget', '[class*="vote-widget"]']);

    var when = time ? text(time).replace(/^(submitted )?(by .*? on )?/i, '').replace(/^on /i, '') : '';
    if (when.length > 60) when = '';

    var head = h('div', { class: 'mgc-c-head' });
    head.appendChild(h('button', { type: 'button', class: 'mgc-fold mgc-link', title: 'Fold this thread', text: '[–]', onclick: function () { setFold(el, !el.classList.contains('mgc-folded')); } }));
    head.appendChild(doc.createTextNode(' '));
    head.appendChild(author ? h('b', null, [h('a', { href: author.href || '#', class: 'mgc-who', text: text(author) })]) : h('b', { text: 'Anonymous' }));
    var meta = h('span', { class: 'byline' });
    if (when) {
      meta.appendChild(doc.createTextNode(' - '));
      meta.appendChild(h('i', null, [permalink ? h('a', { href: permalink.href, class: 'mgc-when', text: when }) : doc.createTextNode(when)]));
    }
    if (score) meta.appendChild(h('span', { class: 'poll-tag', text: ' [' + (/^[−-]/.test(score) || score === '0' ? score : '+' + score.replace(/^\+/, '')) + ']' }));
    if (isNew) meta.appendChild(h('span', { class: 'new-tag', text: ' NEW' }));
    head.appendChild(meta);
    el.appendChild(head);

    var b = h('div', { class: 'mgc-c-body mgc-prose' });
    if (body) moveChildren(body, b);
    else {
      // Unknown shape: take everything that isn't the header bits we already used.
      Array.prototype.slice.call(c.childNodes).forEach(function (n) {
        if (n.nodeType === 1 && (n === links || n === vote || n.contains(author || null) || n.matches('h3, .submitted, .comment-meta, footer'))) return;
        b.appendChild(n);
      });
    }
    el.appendChild(b);

    var foot = h('div', { class: 'mgc-c-foot' });
    if (vote) foot.appendChild(vote);
    if (links) foot.appendChild(links);
    if (foot.childNodes.length) el.appendChild(foot);

    var kids = h('ul', { class: 'mgc-kids' });
    el.appendChild(kids);
    return { el: el, kids: kids };
  }

  // ------------------------------------------------------------------ lists

  function pageHeading(main) {
    var hd = first(main, ['h1.page-title', 'h1#page-title', 'h1']);
    var t = hd ? text(hd) : '';
    return t && !/^(home|front page|mgoblog)$/i.test(t) && location.pathname !== '/' ? t : '';
  }

  function renderList(teasers, main, col) {
    var t = pageHeading(main);
    if (t) col.appendChild(h('h2', { class: 'mgc-page-title', text: t }));

    var list = h('ul', { class: 'thread-list' });
    teasers.forEach(function (tz) {
      var a = first(tz, ['.title-wrapper a', 'h2 a', 'h3 a', '.node-title a', '.views-field-title a', 'header a']) ||
        $$('a[href]', tz).filter(function (x) { return text(x); })[0];
      if (!a || !text(a)) return;
      var li = h('li');
      if (/sticky|pinned|promoted-sticky/.test(tz.className)) li.appendChild(doc.createTextNode('📌 '));
      li.appendChild(h('a', { href: a.href, text: text(a) }));
      var count = $$('.comment-count-wrapper, a[href*="#comments"], a[href*="#comment"], .comment-count, [class*="comment-count"]:not([class*="title-comment-count"]), .views-field-comment-count', tz).map(text).filter(Boolean)[0];
      var tag = null;
      if (count) {
        var n = count.match(/\d[\d,]*/);
        tag = h('span', { class: 'poll-tag', text: '[' + (n ? n[0] + (n[0] === '1' ? ' comment' : ' comments') : count) + ']' });
      }
      var isNew = $('.new, .marker, mark', tz) ? h('span', { class: 'new-tag', text: 'NEW' }) : null;
      li.appendChild(doc.createTextNode(' '));
      li.appendChild(byLine(byline(tz), [tag, isNew]));
      var body = first(tz, ['.views-field-body', '.field-name-body', '.field--name-body', '.content']);
      var para = body && $$('p', body).map(text).filter(function (x) { return x.length > 40; })[0];
      if (para) li.appendChild(h('div', { class: 'mgc-blurb', text: para.length > 240 ? para.slice(0, 240).replace(/\s+\S*$/, '') + '…' : para }));
      list.appendChild(li);
    });
    col.appendChild(list);

    var more = first(main, ['.more-link a', 'a[href*="additional-stories"]']);
    if (more) col.appendChild(h('p', { class: 'page-row' }, [h('b', null, [h('a', { href: more.href, text: text(more) || 'More stories' })])]));

    var pager = first(main, ['.pager', 'nav.pager', 'ul.pager', '.pagination', '.item-list .pager']);
    if (pager) col.appendChild(h('nav', { class: 'page-row' }, [pager]));

    renderSideLists(col);
  }

  // The sidebar's lists (MGoBoard threads, diaries) as board-style bullet lists.
  function renderSideLists(col) {
    $$('#sidebar-second .block-views, .region-sidebar-second .block-views, aside .block-views').forEach(function (blk, i, all) {
      if (all.indexOf(blk) !== i || (blk.parentElement && blk.parentElement.closest('.block-views'))) return;
      var rows = $$('.views-row', blk).filter(function (r) { return $('.views-field-title a', r); });
      if (rows.length < 2) return;
      var title = text($('h2', blk)) || 'More';
      var footer = $('.view-footer a, .more-link a, h2 a', blk);
      var sec = h('section', { class: 'mgc-side' });
      sec.appendChild(h('h3', null, [footer ? h('a', { href: footer.href, text: title }) : title]));
      var ul = h('ul', { class: 'thread-list' });
      rows.forEach(function (r) {
        var a = $('.views-field-title a', r);
        var li = h('li', null, [h('a', { href: a.href, text: text(a) })]);
        var who = $('.views-field-uid a, a.username, a[href*="/users/"]', r);
        var when = text($('.views-field-field-published-date, .views-field-created, time', r));
        var replies = text($('.views-field-comment-count', r));
        var bits = h('span', { class: 'byline' });
        if (who) { bits.appendChild(doc.createTextNode(' - By ')); bits.appendChild(h('b', { text: text(who) })); }
        if (when) { bits.appendChild(doc.createTextNode(' ')); bits.appendChild(h('i', { text: when })); }
        if (replies) bits.appendChild(h('span', { class: 'poll-tag', text: ' [' + replies + ']' }));
        li.appendChild(bits);
        ul.appendChild(li);
      });
      sec.appendChild(ul);
      col.appendChild(sec);
    });
  }

  function renderTable(table, main, col) {
    var t = pageHeading(main) || (location.pathname !== '/' && first(main, ['h1']) ? text(first(main, ['h1'])) : '');
    if (t) col.appendChild(h('h2', { class: 'mgc-page-title', text: t }));

    var heads = $$('thead th', table).map(text);
    var list = h('ul', { class: 'thread-list' });
    $$('tbody tr', table).forEach(function (row) {
      var cells = $$('td', row);
      var links = $$('a[href]', row).filter(function (a) { return text(a); });
      var titleLink = links.filter(function (a) { return !/\/users?\//.test(a.getAttribute('href')); })
        .sort(function (x, y) { return text(y).length - text(x).length; })[0];
      if (!titleLink) return;
      var li = h('li');
      if (/sticky/.test(row.className) || $('.sticky, [class*="sticky"]', row)) li.appendChild(doc.createTextNode('📌 '));
      li.appendChild(h('a', { href: titleLink.href, text: text(titleLink) }));
      var who = { author: links.filter(function (a) { return /\/users?\//.test(a.getAttribute('href')); })[0] || null, when: '' };
      var bits = [];
      cells.forEach(function (td, i) {
        if (td.contains(titleLink) || (who.author && td.contains(who.author))) return;
        var x = text(td);
        if (!x || x.length > 90) return;
        if (!who.when && /ago|\d{1,2}:\d{2}|\d{4}/i.test(x) && !/^\d+$/.test(x)) { who.when = x; return; }
        bits.push(heads[i] && /^\d[\d,]*$/.test(x) ? x + ' ' + heads[i].toLowerCase() : x);
      });
      var extra = [bits.length ? h('span', { class: 'poll-tag', text: '[' + bits.join(', ') + ']' }) : null,
        $('.new, .marker, mark', row) ? h('span', { class: 'new-tag', text: 'NEW' }) : null];
      li.appendChild(doc.createTextNode(' '));
      li.appendChild(who.author || who.when ? byLine(who, extra) : h('span', { class: 'byline' }, extra.filter(Boolean)));
      list.appendChild(li);
    });
    col.appendChild(list);

    var pager = first(main, ['.pager', 'nav.pager', 'ul.pager', '.pagination']);
    if (pager) col.appendChild(h('nav', { class: 'page-row' }, [pager]));
  }

  function renderGeneric(main, col) {
    // If the region we found is thin, take the largest content region on the page instead.
    if (text(main).length < 600) {
      MAIN_SELECTORS.forEach(function (sel) {
        $$(sel).forEach(function (el) {
          if (el !== doc.body && !el.closest(CHROME) && text(el).length > text(main).length) main = el;
        });
      });
    }
    var wrap = h('div', { class: 'message-body mgc-prose mgc-generic' });
    moveChildren(main, wrap);
    $$(CHROME, wrap).forEach(function (el) {
      if (!el.querySelector('form') && !el.matches('form *')) el.remove();
    });
    $$('form', wrap).forEach(function (f) { f.classList.add('board-form'); });
    col.appendChild(wrap);
  }

  function moveChildren(from, to) {
    Array.prototype.slice.call(from.childNodes).forEach(function (n) { to.appendChild(n); });
  }

  function tidy(scope) {
    // Lazy images.
    $$('img', scope).forEach(function (img) {
      var real = img.getAttribute('data-src') || img.getAttribute('data-lazy-src') || img.getAttribute('data-original');
      if (real && (!img.getAttribute('src') || /data:image|blank|spacer|placeholder/.test(img.getAttribute('src')))) img.src = real;
      img.removeAttribute('width'); img.removeAttribute('height');
      img.loading = 'lazy';
    });
    // Videos keep their shape.
    $$('iframe', scope).forEach(function (f) {
      var src = f.getAttribute('src') || '';
      if (/youtube|youtu\.be|vimeo|streamable|gfycat|twitch|espn|cbssports|bigten/i.test(src)) {
        var w = h('div', { class: 'mgc-video' });
        f.parentNode.insertBefore(w, f);
        w.appendChild(f);
      }
      f.removeAttribute('width'); f.removeAttribute('height');
    });
    // Wide tables scroll instead of breaking the column.
    $$('.mgc-prose table', scope).forEach(function (t) {
      if (t.parentElement.classList.contains('mgc-scroll')) return;
      var w = h('div', { class: 'mgc-scroll' });
      t.parentNode.insertBefore(w, t);
      w.appendChild(t);
    });
    // Cells and highlights with their own background get text that reads on it.
    $$('.mgc-prose [style*="background"], .mgc-prose [bgcolor]', scope).forEach(function (el) {
      // Page-sized boxes lose their background instead (a white panel in dark mode reads as a hole).
      if (el.matches('div, section, article, header, aside, figure, main')) { el.style.removeProperty('background'); el.style.removeProperty('background-color'); return; }
      var bg = el.style.backgroundColor || el.getAttribute('bgcolor');
      if (!bg || el.style.color) return;
      var probe = doc.createElement('i'); probe.style.color = bg; doc.body.appendChild(probe);
      var rgb = (getComputedStyle(probe).color.match(/\d+(\.\d+)?/g) || []).map(Number); probe.remove();
      if (rgb.length < 3 || (rgb.length > 3 && rgb[3] === 0)) return;
      var lum = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2];
      el.style.color = lum > 140 ? '#1d1d1b' : '#ffffff';
    });
    // Old-fashioned inline typography fights the layout; keep colour, drop the rest.
    $$('.mgc-prose [style], .mgc-prose font', scope).forEach(function (el) {
      if (el.closest('table')) return;
      ['font-family', 'font-size', 'line-height', 'width', 'max-width', 'min-width', 'float', 'margin-left', 'margin-right', 'position', 'height'].forEach(function (p) { el.style.removeProperty(p); });
      if (el.tagName === 'FONT') { el.removeAttribute('face'); el.removeAttribute('size'); }
    });
    $$('.mgc-prose [align]', scope).forEach(function (el) { if (!el.closest('table')) el.removeAttribute('align'); });
    // Stray empty paragraphs and spacers.
    $$('.mgc-prose p', scope).forEach(function (p) {
      if (!text(p) && !p.querySelector('img, iframe, video, embed, object, br + br')) p.remove();
    });
    // External links open in a new tab.
    $$('.mgc-prose a[href^="http"]', scope).forEach(function (a) {
      if (a.hostname && a.hostname !== location.hostname) { a.target = '_blank'; a.rel = 'noopener'; }
    });
  }

  // ----------------------------------------------------------------- styles

  // ----------------------------------------------------------------- styles

  function injectStyles() {
    var css = String.raw`
body.mgc-on { margin:0 !important; padding:0 !important; background:var(--bg) !important; min-width:0 !important; }
body.mgc-on > :not(#mgc-root):not(#mgc-parked):not([role="dialog"]):not(.ui-dialog):not(.ui-widget-overlay):not([class*="lightbox"]):not([id*="lightbox"]):not([class*="colorbox"]):not(#cboxOverlay):not(#colorbox):not([class*="modal"]) { display:none !important; }
#mgc-parked { display:none !important; }

#mgc-root {
  --bg:#fff; --text:#000; --link:#00e; --link-visited:#551a8b; --muted:#333; --hint:#555; --faint:#777;
  --border:#999; --table-border:#bbb; --flash-bg:#ffeaea; --flash-border:#c00; --input-bg:#fff; --input-text:#000; --stripe:#f4f4f4;
  --target:#fff6c2;
  background:var(--bg); color:var(--text); min-height:100vh;
  font-family:Verdana, Geneva, sans-serif; font-size:13px; line-height:normal;
  padding:12px 16px 24px; text-align:left;
}
#mgc-root[data-size="1"] { zoom:1.15; }
#mgc-root[data-size="2"] { zoom:1.35; }
#mgc-root[data-theme="dark"] {
  --bg:#1a1a1b; --text:#d7d7d7; --link:#8ab4f8; --link-visited:#c58af9; --muted:#aaa; --hint:#999; --faint:#888;
  --border:#555; --table-border:#444; --flash-bg:#3a1f1f; --flash-border:#c66; --input-bg:#2a2a2b; --input-text:#ddd; --stripe:#222; --target:#3a3520;
}
@media (prefers-color-scheme: dark) {
  #mgc-root[data-theme="auto"] {
    --bg:#1a1a1b; --text:#d7d7d7; --link:#8ab4f8; --link-visited:#c58af9; --muted:#aaa; --hint:#999; --faint:#888;
    --border:#555; --table-border:#444; --flash-bg:#3a1f1f; --flash-border:#c66; --input-bg:#2a2a2b; --input-text:#ddd; --stripe:#222; --target:#3a3520;
  }
}
#mgc-root[data-theme="goblue"] {
  --bg:#00274c; --text:#ffcb05; --link:#ffcb05; --link-visited:#c4a339; --muted:#e8c93a; --hint:#d9bc2e; --faint:#b89f28;
  --border:#ffcb05; --table-border:#3d5a7d; --flash-bg:#3a1f1f; --flash-border:#ff9d9d; --input-bg:#001b36; --input-text:#ffcb05; --stripe:#003058; --target:#0b3a66;
}
#mgc-root *, #mgc-root *::before, #mgc-root *::after { box-sizing:border-box; }
#mgc-root a { color:var(--link); text-decoration:underline; }
#mgc-root a:visited { color:var(--link-visited); }
#mgc-root .nb { white-space:nowrap; }

/* buttons: blue with maize text, as on the board */
#mgc-root button, #mgc-root input[type="submit"], #mgc-root input[type="button"] {
  -webkit-appearance:none; appearance:none; font-family:inherit; font-size:13px; line-height:normal;
  background:#00274c; color:#ffcb05; border:1px solid #ffcb05; border-radius:3px; padding:3px 10px; font-weight:bold; cursor:pointer; width:auto; height:auto; }
#mgc-root[data-theme="goblue"] button, #mgc-root[data-theme="goblue"] input[type="submit"] { background:#ffcb05; color:#00274c; border-color:#00274c; }
/* links that are buttons underneath */
#mgc-root button.mgc-link, #mgc-root[data-theme="goblue"] button.mgc-link {
  background:none; border:0; border-radius:0; padding:0; font-size:inherit; font-weight:normal; color:var(--link); text-decoration:underline; white-space:nowrap; }

/* header */
#mgc-root .board-title { text-align:center; font-size:22px; font-weight:bold; margin:14px 0 10px; font-family:inherit; letter-spacing:0; }
#mgc-root .board-title a, #mgc-root .board-title a:visited { color:inherit; text-decoration:none; }
#mgc-root .links-row, #mgc-root .nav-row, #mgc-root .page-row { text-align:center; margin:9px 0; }
#mgc-root .nav-row { display:block; }
#mgc-root form.mgc-search { display:inline; margin:0; padding:0; }
#mgc-root .mgc-search > *, #mgc-root .mgc-search div, #mgc-root .mgc-search .form-item { display:inline; margin:0; padding:0; }
#mgc-root .mgc-search label, #mgc-root .mgc-search .element-invisible, #mgc-root .mgc-search .visually-hidden, #mgc-root .mgc-search [type="hidden"] { display:none !important; }
#mgc-root .mgc-search input[type="search"], #mgc-root .mgc-search input[type="text"] {
  display:inline-block; width:150px; font-family:inherit; font-size:13px; padding:2px 6px; margin:0 4px 0 0;
  background:var(--input-bg); color:var(--input-text); border:1px solid var(--border); border-radius:0; height:auto; }
#mgc-root .mgc-search input[type="submit"], #mgc-root .mgc-search button { display:inline-block; padding:1px 8px; }
#mgc-root .mgc-search, #mgc-root .mgc-search * { position:static !important; float:none !important; transform:none !important; vertical-align:baseline; }
#mgc-root .mgc-search input { margin-top:0 !important; margin-bottom:0 !important; box-shadow:none; text-indent:0; background-image:none; }
#mgc-root .mgc-search input[type="submit"] { color:#ffcb05 !important; font-size:13px !important; line-height:normal !important; }
#mgc-root .mgc-blurb { font-size:12px; color:var(--hint); margin:2px 0 8px; line-height:1.45; }
#mgc-root .mgc-side { margin:24px 0 0; border-top:1px solid var(--border); padding-top:10px; }
#mgc-root .mgc-side h3 { margin:0 0 4px; font-size:15px; font-weight:bold; font-family:inherit; }
#mgc-root .mgc-side h3 a { color:inherit; }

#mgc-root .mgc-col { max-width:860px; margin:0 auto; }
#mgc-root .mgc-flash { border:1px solid var(--flash-border); background:var(--flash-bg); padding:4px 10px; margin:10px auto; max-width:600px; text-align:center; }
#mgc-root .mgc-flash * { margin:0; font:inherit; color:inherit; background:none; border:0; padding:0; }

/* a post */
#mgc-root .message-box { margin:12px 0; }
#mgc-root .message-box > h2, #mgc-root .mgc-page-title { margin:0 0 4px; font-size:22px; font-weight:bold; font-family:inherit; line-height:1.2; letter-spacing:0; color:var(--text); }
#mgc-root .mgc-page-title { margin:12px 0 8px; }
#mgc-root .byline { font-size:11px; }
#mgc-root .byline b { font-size:12px; }
#mgc-root .byline i { color:var(--muted); }
#mgc-root .byline i a { color:inherit; text-decoration:none; }
#mgc-root .byline i a:hover { text-decoration:underline; }
#mgc-root .poll-tag { font-size:10px; color:var(--link); font-weight:bold; font-style:normal; }
#mgc-root .new-tag { font-size:10px; font-weight:bold; color:#00274c; background:#ffcb05; padding:0 3px; font-style:normal; }
#mgc-root .mgc-vote { margin:8px 0; font-size:12px; }
#mgc-root .mgc-footer { margin-top:40px; text-align:center; font-size:11px; color:var(--faint); }
#mgc-root .mgc-footer button.mgc-link { color:var(--faint); }

/* what people wrote: the site's markup, flattened to the board's type */
#mgc-root .message-body { margin:12px 0; line-height:1.5; overflow-wrap:break-word; }
#mgc-root .mgc-prose, #mgc-root .mgc-prose p, #mgc-root .mgc-prose li, #mgc-root .mgc-prose div, #mgc-root .mgc-prose span, #mgc-root .mgc-prose font, #mgc-root .mgc-prose em, #mgc-root .mgc-prose strong {
  font-family:Verdana, Geneva, sans-serif !important; color:inherit; background-image:none; }
#mgc-root .mgc-prose div, #mgc-root .mgc-prose section, #mgc-root .mgc-prose article, #mgc-root .mgc-prose header, #mgc-root .mgc-prose aside, #mgc-root .mgc-prose figure {
  float:none !important; width:auto !important; max-width:100% !important; position:static !important; background-color:transparent !important; box-shadow:none !important; border-radius:0 !important; }
#mgc-root .mgc-prose p { margin:0 0 1em; font-size:13px; }
#mgc-root .mgc-prose h1, #mgc-root .mgc-prose h2, #mgc-root .mgc-prose h3, #mgc-root .mgc-prose h4, #mgc-root .mgc-prose h5 {
  font-family:Verdana, Geneva, sans-serif !important; font-weight:bold; color:var(--text); background:none; line-height:1.3; letter-spacing:0; text-transform:none; margin:1.4em 0 .5em; }
#mgc-root .mgc-prose h1 { font-size:18px; } #mgc-root .mgc-prose h2 { font-size:16px; } #mgc-root .mgc-prose h3 { font-size:14px; } #mgc-root .mgc-prose h4, #mgc-root .mgc-prose h5 { font-size:13px; }
#mgc-root .mgc-prose img, #mgc-root .mgc-prose video { max-width:100% !important; height:auto !important; float:none !important; display:block; margin:8px 0; }
#mgc-root .mgc-prose img[src*="emoticon"], #mgc-root .mgc-prose img[src*="smil"], #mgc-root .mgc-prose img[src*="emoji"] { display:inline; margin:0; vertical-align:middle; }
#mgc-root .mgc-prose blockquote { margin:8px 0 8px 12px; padding:0 0 0 10px; border-left:2px solid var(--border); color:var(--muted); background:none; font-style:normal; font-size:13px; }
#mgc-root .mgc-prose ul, #mgc-root .mgc-prose ol { margin:0 0 1em 22px; padding:0; }
#mgc-root .mgc-prose li { margin:3px 0; }
#mgc-root .mgc-prose hr { border:0; border-top:1px solid var(--border); margin:16px 0; }
#mgc-root .mgc-prose pre, #mgc-root .mgc-prose code { font-family:"Courier New", monospace; font-size:12px; }
#mgc-root .mgc-prose pre { overflow:auto; }
#mgc-root .mgc-prose iframe { max-width:100%; border:0; }
#mgc-root .mgc-video { position:relative; aspect-ratio:16/9; max-width:640px; margin:8px 0; }
#mgc-root .mgc-video iframe { position:absolute; inset:0; width:100% !important; height:100% !important; }

/* tables: the board's admin-table look */
#mgc-root .mgc-scroll { overflow-x:auto; margin:8px 0 12px; }
#mgc-root .mgc-prose table { border-collapse:collapse; width:auto !important; background:none; }
#mgc-root .mgc-prose th, #mgc-root .mgc-prose td { border:1px solid var(--table-border); padding:3px 8px; font-size:12px; text-align:left; vertical-align:top; font-family:Verdana, Geneva, sans-serif !important; }
#mgc-root .mgc-prose th { font-weight:bold; white-space:nowrap; }
#mgc-root .mgc-prose td * { margin:0; font-size:inherit; }

/* threads: nested bullets, disc then circle then square */
#mgc-root ul.thread-list, #mgc-root ul.thread-list ul { list-style-type:disc; margin:4px 0 4px 22px; padding:0; }
#mgc-root ul.thread-list ul { list-style-type:circle; }
#mgc-root ul.thread-list ul ul { list-style-type:square; }
#mgc-root ul.thread-list ul ul ul { list-style-type:disc; }
#mgc-root ul.thread-list li { margin:5px 0; padding:0; background:none; border:0; }
#mgc-root ul.thread-list li::before { content:none; }
#mgc-root ul.mgc-kids:empty { display:none; }

/* comments */
#mgc-root .mgc-comments { margin:28px 0 0; border-top:1px solid var(--border); padding-top:10px; }
#mgc-root .mgc-comments-head { margin:0 0 8px; }
#mgc-root .mgc-comments ul.thread-list { margin-left:18px; }
#mgc-root .mgc-c > .mgc-c-head { line-height:1.4; }
#mgc-root .mgc-fold { color:var(--faint) !important; text-decoration:none !important; font-family:"Courier New", monospace !important; font-size:12px !important; }
#mgc-root .mgc-c-body { margin:2px 0 4px; line-height:1.5; }
#mgc-root .mgc-c-body p { margin:0 0 .6em; }
#mgc-root .mgc-c-body > :last-child { margin-bottom:0; }
#mgc-root .mgc-c-foot { font-size:11px; color:var(--faint); margin:0 0 8px; }
#mgc-root .mgc-c-foot ul, #mgc-root .mgc-c-foot li { display:inline; list-style:none; margin:0 8px 0 0; padding:0; }
#mgc-root .mgc-c-foot a { color:var(--faint); }
#mgc-root .mgc-c-foot a:hover { color:var(--link); }
#mgc-root .mgc-c-foot .rate-widget, #mgc-root .mgc-c-foot .vud-widget { display:inline; margin-right:8px; }
#mgc-root .mgc-dup { display:none !important; }
#mgc-root .mgc-folded > .mgc-c-body, #mgc-root .mgc-folded > .mgc-c-foot, #mgc-root .mgc-folded > .mgc-kids { display:none; }
#mgc-root .mgc-c.mgc-target > .mgc-c-body { background:var(--target); }

/* pager: Page: 1 2 3 next */
#mgc-root .page-row { margin:16px 0; }
#mgc-root .page-row ul, #mgc-root .page-row li { display:inline; list-style:none; margin:0 4px; padding:0; background:none; border:0; }
#mgc-root .page-row .pager-current, #mgc-root .page-row .is-active, #mgc-root .page-row .current { font-weight:bold; }
#mgc-root .page-row .is-active a { color:inherit; text-decoration:none; }

/* forms */
#mgc-root form.board-form { max-width:640px; margin:12px 0; }
#mgc-root form.board-form label { display:block; margin-top:10px; font-weight:bold; font-size:13px; }
#mgc-root form.board-form input[type="text"], #mgc-root form.board-form input[type="email"], #mgc-root form.board-form input[type="password"], #mgc-root form.board-form textarea {
  width:100%; font-family:inherit; font-size:13px; padding:5px 10px; background:var(--input-bg); color:var(--input-text); border:1px solid var(--border); border-radius:0; }
#mgc-root form.board-form textarea { height:160px; }
#mgc-root form.board-form input[type="submit"], #mgc-root form.board-form button { margin:12px 8px 0 0; padding:4px 14px; }
#mgc-root form.board-form .description, #mgc-root form.board-form .filter-wrapper, #mgc-root form.board-form .filter-help, #mgc-root form.board-form .filter-guidelines { font-size:11px; color:var(--hint); font-weight:normal; }
#mgc-root .mgc-reply-head { margin:20px 0 0; }

@media (max-width: 480px) {
  #mgc-root { padding:12px 8px 24px; }
  #mgc-root .links-row, #mgc-root .nav-row { font-size:12px; }
  #mgc-root .mgc-search input[type="search"], #mgc-root .mgc-search input[type="text"] { width:110px; }
  #mgc-root ul.thread-list ul { margin-left:14px; }
  #mgc-root form.board-form input[type="text"], #mgc-root form.board-form textarea { width:calc(100% - 12px); }
}
@media print {
  #mgc-root .nav-row, #mgc-root .mgc-c-foot, #mgc-root .mgc-fold, #mgc-root form.board-form, #mgc-root .mgc-reply-head, #mgc-root .mgc-footer { display:none !important; }
}
`;
    var st = doc.createElement('style');
    st.id = 'mgc-style';
    st.textContent = css;
    doc.head.appendChild(st);
  }
})();

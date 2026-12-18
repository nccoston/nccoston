// ==UserScript==
// @name         MGoBlog, Clean
// @namespace    https://github.com/nccoston/nccoston/tree/master/mgoclean
// @version      1.0.0
// @description  Redraws mgoblog.com as one readable column: real type, threaded comments you can fold, no sidebars or clutter.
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
      alert('MGoBlog, Clean works on mgoblog.com. Open a page there, then tap this bookmark again.');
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
      console.error('[MGoBlog, Clean] left the page as it was:', err);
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
    t = $$('.views-row', main).filter(function (r) { return $('h2 a, h3 a, .views-field-title a', r); });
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
    var main = findMain();
    if (!main || text(main).length < 80) return; // nothing we can trust: leave it alone

    var node = findFullNode(main);
    var teasers = node ? [] : findTeasers(main);
    var table = node || teasers.length ? null : findTable(main);

    var shell = makeShell();
    var col = shell.col;

    var messages = $$('.messages, .alert, [role="alert"], .status-message').filter(isVisibleish);
    messages.forEach(function (m) { col.appendChild(h('div', { class: 'mgc-msg' }, [m])); });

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

  // ------------------------------------------------------------------ shell

  var NAV_WORDS = /^(mgo)?(board|forum|diaries|diary|podcast|mgopodcast|hockey|basketball|recruiting|about|subscribe|premium|log ?in|log ?out|sign ?in|register|my account|account|profile|inbox|messages|new posts|tracker|recent)$/i;

  function makeShell() {
    var root = h('div', { id: 'mgc-root' });
    var bar = h('header', { class: 'mgc-bar' });
    var inner = h('div', { class: 'mgc-bar-in' });
    inner.appendChild(h('a', { class: 'mgc-mark', href: '/' }, [h('span', { text: 'MGo' }), 'Blog']));

    var nav = h('nav', { class: 'mgc-nav' });
    var seen = {};
    $$('a[href]').forEach(function (a) {
      var t = text(a);
      if (!t || t.length > 24 || !NAV_WORDS.test(t) || a.closest('.node, .comment, #comments, article')) return;
      var key = t.toLowerCase().replace(/\s/g, '');
      if (seen[key]) return;
      seen[key] = 1;
      nav.appendChild(h('a', { href: a.href, text: t }));
    });
    inner.appendChild(nav);

    var tools = h('div', { class: 'mgc-tools' });
    var search = first(doc, ['form[action*="search"]', 'form#search-block-form', 'form.search-form', 'form[role="search"]']);
    if (search && !search.closest('.node, #comments')) {
      var q = $('input[type="search"], input[type="text"]', search);
      if (q) {
        q.setAttribute('placeholder', 'Search');
        search.classList.add('mgc-search');
        tools.appendChild(search);
      }
    }
    tools.appendChild(h('button', { class: 'mgc-btn', title: 'Smaller text', text: 'A−', onclick: function () { prefs.size = Math.max(-2, prefs.size - 1); savePrefs(); applyPrefs(); } }));
    tools.appendChild(h('button', { class: 'mgc-btn', title: 'Larger text', text: 'A+', onclick: function () { prefs.size = Math.min(4, prefs.size + 1); savePrefs(); applyPrefs(); } }));
    tools.appendChild(h('button', { class: 'mgc-btn mgc-theme', title: 'Light, dark or follow the system', onclick: function () {
      prefs.theme = { auto: 'light', light: 'dark', dark: 'auto' }[prefs.theme] || 'auto';
      savePrefs(); applyPrefs();
    } }));
    tools.appendChild(h('button', { class: 'mgc-btn', title: 'Show the site as it was, for this tab', text: 'Original', onclick: function () {
      if (MODE !== 'bookmarklet') sessionStorage.setItem(OFF_KEY, '1');
      location.reload();
    } }));
    inner.appendChild(tools);
    bar.appendChild(inner);
    root.appendChild(bar);

    var col = h('main', { class: 'mgc-col' });
    root.appendChild(col);
    return { root: root, col: col };
  }

  function applyPrefs() {
    var r = doc.getElementById('mgc-root');
    if (!r) return;
    r.setAttribute('data-theme', prefs.theme);
    r.style.setProperty('--mgc-step', prefs.size);
    var b = $('.mgc-theme', r);
    if (b) b.textContent = { auto: 'Auto', light: 'Light', dark: 'Dark' }[prefs.theme];
  }

  function addRestoreButton() {
    var b = doc.createElement('button');
    b.textContent = 'Clean view';
    b.setAttribute('style', 'position:fixed;right:16px;bottom:16px;z-index:2147483647;font:600 14px/1 system-ui,sans-serif;' +
      'padding:10px 14px;border-radius:999px;border:0;background:#00274c;color:#ffcb05;box-shadow:0 2px 10px rgba(0,0,0,.3);cursor:pointer');
    b.onclick = function () { sessionStorage.removeItem(OFF_KEY); location.reload(); };
    doc.body.appendChild(b);
  }

  // ------------------------------------------------------------------- post

  function renderPost(node, main, col) {
    var art = h('article', { class: 'mgc-post' });

    var titleEl = first(node, ['h1', '.node-title', 'h2.title', 'header h2', 'h2']) || first(main, ['h1.page-title', 'h1#page-title', 'h1']) || $('h1');
    var title = titleEl ? text(titleEl) : cleanTitle((($('meta[property="og:title"]') || {}).content) || doc.title);
    art.appendChild(h('h1', { class: 'mgc-title', text: title }));

    var meta = byline(node);
    if (meta) art.appendChild(meta);

    var vote = first(node, ['.rate-widget', '.vud-widget', '[class*="vote-widget"]', '.plus1-widget']);

    var body = first(node, ['.field-name-body', '.field--name-body', '.node-body', '.body', '[property="content:encoded"]', '.content .field-item', '.node-content', '.content']);
    if (!body) body = densestBlock(node) || node;
    var bodyWrap = h('div', { class: 'mgc-prose' });
    moveChildren(body, bodyWrap);
    art.appendChild(bodyWrap);

    var tags = uniqueLinks($$('a[href*="/taxonomy/term/"], a[href*="/tags/"], .field-name-field-tags a, .field--name-field-tags a, .tags a', node));
    if (tags.length) art.appendChild(h('div', { class: 'mgc-tags' }, tags.map(function (a) { return h('a', { href: a.href, text: text(a) }); })));
    if (vote) art.appendChild(h('div', { class: 'mgc-vote' }, [vote]));

    col.appendChild(art);

    var pager = first(main, ['.node-navigation', '.book-navigation', '.pager']);
    if (pager && !pager.closest('#comments')) col.appendChild(h('nav', { class: 'mgc-pager' }, [pager]));

    renderComments(main, col);
  }

  function byline(scope) {
    var sub = first(scope, ['.submitted', '.node-meta', '.meta', '.byline', '.node__meta', 'footer']);
    var author = first(scope, ['a.username', '.username', '[rel="author"]', '.author a', 'a[href*="/users/"]', 'a[href*="/user/"]']);
    var time = first(scope, ['time[datetime]', '.date', '.created']);
    var when = time ? (time.getAttribute('datetime') && !text(time) ? fmtDate(time.getAttribute('datetime')) : text(time)) : '';
    if (!when) {
      var pub = $('meta[property="article:published_time"]');
      if (pub) when = fmtDate(pub.content);
    }
    if (!when && sub) {
      var m = text(sub).match(/(\w+day,?\s+)?[A-Z][a-z]+\.? \d{1,2}(st|nd|rd|th)?,? \d{4}(\s*(at|-)?\s*\d{1,2}:\d{2}\s*[ap]m)?|\d{1,2}\/\d{1,2}\/\d{2,4}(\s*-\s*\d{1,2}:\d{2}\s*[ap]m)?/i);
      if (m) when = m[0];
    }
    if (!author && !when && !sub) return null;
    var line = h('div', { class: 'mgc-byline' });
    if (author) line.appendChild(h('a', { class: 'mgc-author', href: author.href || '#', text: text(author) }));
    if (when) line.appendChild(h('span', { class: 'mgc-when', text: when }));
    if (!author && !when && sub) line.appendChild(doc.createTextNode(text(sub)));
    return line;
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
    var head = h('div', { class: 'mgc-comments-head' }, [h('h2', { text: comments.length ? comments.length + (comments.length === 1 ? ' comment' : ' comments') : 'Comments' })]);
    if (comments.length > 3) {
      head.appendChild(h('button', { class: 'mgc-btn', text: 'Fold replies', onclick: function (e) {
        var folding = e.target.textContent === 'Fold replies';
        $$('.mgc-c.mgc-depth-0', sec).forEach(function (c) { if ($('.mgc-kids > .mgc-c', c)) c.classList.toggle('mgc-folded', folding); });
        e.target.textContent = folding ? 'Unfold all' : 'Fold replies';
      } }));
    }
    sec.appendChild(head);

    var stack = [{ depth: -1, kids: sec }];
    comments.forEach(function (c) {
      var depth = commentDepth(c, box);
      var item = renderComment(c, depth);
      while (stack.length > 1 && stack[stack.length - 1].depth >= depth) stack.pop();
      stack[stack.length - 1].kids.appendChild(item.el);
      stack.push({ depth: depth, kids: item.kids });
    });

    var pager = box && first(box, ['.pager', 'nav.pager', '.pagination']);
    if (pager) sec.appendChild(h('nav', { class: 'mgc-pager' }, [pager]));

    if (form) {
      sec.appendChild(h('h3', { class: 'mgc-reply-head', text: 'Add a comment' }));
      form.classList.add('mgc-form');
      sec.appendChild(form);
    }
    col.appendChild(sec);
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

  function renderComment(c, depth) {
    var anchor = c.id || (c.previousElementSibling && c.previousElementSibling.matches('a[id^="comment-"]') ? c.previousElementSibling.id : '');
    var el = h('div', { class: 'mgc-c mgc-depth-' + Math.min(depth, 1) });
    if (anchor) { el.id = anchor; if (c.id) c.removeAttribute('id'); }
    if (/\bnew\b|unread/.test(c.className) || $('.new, mark.new, .comment-new', c)) el.classList.add('mgc-new');

    var author = first(c, ['a.username', '.username', '.comment-author a', '.comment-author', '[rel="author"]', '.author a', 'a[href*="/users/"]', 'a[href*="/user/"]']);
    var time = first(c, ['time', '.comment-date', '.submitted .date', '.permalink', '.submitted', '.comment-time', '.created']);
    var permalink = first(c, ['a.permalink', 'a[href*="#comment-"]', 'a[href*="/comment/"]']);
    var scoreEl = $$('[class*="point"], [class*="score"], [class*="rating"], [class*="vote-count"], .rate-info', c)
      .filter(function (e) { return /^[+−-]?\d+/.test(text(e)); })[0];
    var score = scoreEl ? text(scoreEl) : '';
    if (scoreEl && !scoreEl.querySelector('a, button, input')) scoreEl.classList.add('mgc-dup');
    var body = first(c, ['.field-name-comment-body', '.field--name-comment-body', '.comment-body', '.comment-content', '.comment__content', '.content']);
    var links = first(c, ['ul.links', '.links', '.comment-links', '.comment__links']);
    var vote = first(c, ['.rate-widget', '.vud-widget', '[class*="vote-widget"]']);

    var head = h('div', { class: 'mgc-c-head' });
    var fold = h('button', { class: 'mgc-fold', title: 'Fold this thread', 'aria-label': 'Fold this thread', onclick: function () { el.classList.toggle('mgc-folded'); } });
    head.appendChild(fold);
    head.appendChild(author ? h('a', { class: 'mgc-author', href: author.href || '#', text: text(author) }) : h('span', { class: 'mgc-author', text: 'Anonymous' }));
    if (score) head.appendChild(h('span', { class: 'mgc-score', text: score.match(/^[+−-]?\d+/)[0] }));
    var when = time ? text(time).replace(/^(submitted )?(by .*? on )?/i, '').replace(/^on /i, '') : '';
    if (when && when.length < 60) {
      head.appendChild(permalink ? h('a', { class: 'mgc-when', href: permalink.href, text: when }) : h('span', { class: 'mgc-when', text: when }));
    } else if (anchor) {
      head.appendChild(h('a', { class: 'mgc-when', href: '#' + anchor, text: '#' }));
    }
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

    var kids = h('div', { class: 'mgc-kids' });
    el.appendChild(kids);
    return { el: el, kids: kids };
  }

  // ------------------------------------------------------------------ lists

  function renderList(teasers, main, col) {
    var heading = first(main, ['h1.page-title', 'h1#page-title', 'h1']);
    if (heading && location.pathname !== '/') col.appendChild(h('h1', { class: 'mgc-title', text: text(heading) }));

    var list = h('ol', { class: 'mgc-list' });
    teasers.forEach(function (t) {
      var a = first(t, ['h2 a', 'h3 a', '.node-title a', '.views-field-title a', 'header a', 'a']);
      if (!a) return;
      var li = h('li', { class: 'mgc-item' });
      li.appendChild(h('a', { class: 'mgc-item-title', href: a.href, text: text(a) }));
      var meta = byline(t);
      var count = $$('a[href*="#comments"], a[href*="#comment"], .comment-count, [class*="comment-count"], .views-field-comment-count', t).map(text).filter(Boolean)[0];
      if (meta || count) {
        meta = meta || h('div', { class: 'mgc-byline' });
        if (count) meta.appendChild(h('span', { class: 'mgc-count', text: /\d/.test(count) ? count.replace(/^(\d+).*$/, '$1') + ' comments' : count }));
        li.appendChild(meta);
      }
      var img = $('img[src], img[data-src]', t);
      var body = first(t, ['.field-name-body', '.field--name-body', '.views-field-body', '.content', '.node-content']);
      var blurb = text(body || t).replace(text(a), '').trim();
      if (img && !/avatar|user-picture|icon|logo|pixel/i.test(img.className + img.src) && (img.naturalWidth || img.width || 200) > 80) {
        li.classList.add('mgc-has-thumb');
        var i = h('img', { class: 'mgc-thumb', src: img.getAttribute('data-src') || img.src, alt: '', loading: 'lazy' });
        li.insertBefore(h('a', { href: a.href, tabindex: '-1', 'aria-hidden': 'true' }, [i]), li.firstChild);
      }
      if (blurb) li.appendChild(h('p', { class: 'mgc-blurb', text: blurb.length > 280 ? blurb.slice(0, 280).replace(/\s+\S*$/, '') + '…' : blurb }));
      list.appendChild(li);
    });
    col.appendChild(list);

    var pager = first(main, ['.pager', 'nav.pager', 'ul.pager', '.pagination', '.item-list .pager']);
    if (pager) col.appendChild(h('nav', { class: 'mgc-pager' }, [pager]));
  }

  function renderTable(table, main, col) {
    var heading = first(main, ['h1.page-title', 'h1#page-title', 'h1']);
    if (heading) col.appendChild(h('h1', { class: 'mgc-title', text: text(heading) }));

    var heads = $$('thead th', table).map(text);
    var list = h('ol', { class: 'mgc-list mgc-topics' });
    $$('tbody tr', table).forEach(function (row) {
      var cells = $$('td', row);
      var links = $$('a[href]', row).filter(function (a) { return text(a); });
      var titleLink = links.filter(function (a) { return !/\/users?\//.test(a.getAttribute('href')); })
        .sort(function (x, y) { return text(y).length - text(x).length; })[0];
      if (!titleLink) return;
      var li = h('li', { class: 'mgc-item' + (/sticky/.test(row.className) || $('.sticky, [class*="sticky"]', row) ? ' mgc-sticky' : '') + ($('.new, .marker, mark', row) ? ' mgc-new' : '') });
      li.appendChild(h('a', { class: 'mgc-item-title', href: titleLink.href, text: text(titleLink) }));
      var bits = [];
      cells.forEach(function (td, i) {
        if (td.contains(titleLink)) return;
        var t = text(td);
        if (!t || t.length > 90) return;
        var label = heads[i] && /repl|post|view|comment/i.test(heads[i]) && /^\d+$/.test(t) ? t + ' ' + heads[i].toLowerCase() : t;
        bits.push(label);
      });
      if (bits.length) li.appendChild(h('div', { class: 'mgc-byline' }, bits.map(function (b) { return h('span', { text: b }); })));
      list.appendChild(li);
    });
    col.appendChild(list);

    var pager = first(main, ['.pager', 'nav.pager', 'ul.pager', '.pagination']);
    if (pager) col.appendChild(h('nav', { class: 'mgc-pager' }, [pager]));
  }

  function renderGeneric(main, col) {
    var wrap = h('div', { class: 'mgc-prose mgc-generic' });
    moveChildren(main, wrap);
    $$(CHROME, wrap).forEach(function (el) {
      if (!el.querySelector('form') && !el.matches('form *')) el.remove();
    });
    col.appendChild(wrap);
  }

  function moveChildren(from, to) {
    Array.prototype.slice.call(from.childNodes).forEach(function (n) { to.appendChild(n); });
  }

  // ------------------------------------------------------------- tidy prose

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

  function injectStyles() {
    var css = String.raw`
body.mgc-on { margin:0 !important; padding:0 !important; background:var(--mgc-bg) !important; min-width:0 !important; }
body.mgc-on > :not(#mgc-root):not(#mgc-parked):not([role="dialog"]):not(.ui-dialog):not(.ui-widget-overlay):not([class*="lightbox"]):not([id*="lightbox"]):not([class*="colorbox"]):not(#cboxOverlay):not(#colorbox):not([class*="modal"]) { display:none !important; }
#mgc-parked { display:none !important; }

#mgc-root {
  --mgc-step: 0;
  --mgc-blue:#00274c; --mgc-maize:#ffcb05;
  --mgc-bg:#fbfaf7; --mgc-paper:#ffffff; --mgc-ink:#1d1d1b; --mgc-soft:#5d5a53; --mgc-faint:#8b877d;
  --mgc-rule:#e6e2d9; --mgc-link:#174a8b; --mgc-hl:#fff6d0; --mgc-code:#f2efe8;
  --mgc-serif: "Iowan Old Style","Charter","Source Serif 4","Source Serif Pro",Georgia,"Times New Roman",serif;
  --mgc-sans: system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;
  --mgc-fs: calc(19px + var(--mgc-step) * 1.5px);
  background:var(--mgc-bg); color:var(--mgc-ink); min-height:100vh;
  font: 400 var(--mgc-fs)/1.65 var(--mgc-serif);
  -webkit-font-smoothing:antialiased; text-rendering:optimizeLegibility;
}
#mgc-root[data-theme="dark"] { --mgc-bg:#12151a; --mgc-paper:#181c22; --mgc-ink:#e7e4dc; --mgc-soft:#a9a597; --mgc-faint:#7e7a6f; --mgc-rule:#2a3039; --mgc-link:#ffd54a; --mgc-hl:#2b2a18; --mgc-code:#20252d; }
@media (prefers-color-scheme: dark) {
  #mgc-root[data-theme="auto"] { --mgc-bg:#12151a; --mgc-paper:#181c22; --mgc-ink:#e7e4dc; --mgc-soft:#a9a597; --mgc-faint:#7e7a6f; --mgc-rule:#2a3039; --mgc-link:#ffd54a; --mgc-hl:#2b2a18; --mgc-code:#20252d; }
}
#mgc-root *, #mgc-root *::before, #mgc-root *::after { box-sizing:border-box; }

/* bar */
#mgc-root .mgc-bar { position:sticky; top:0; z-index:50; background:var(--mgc-blue); color:#fff; font:500 14px/1 var(--mgc-sans); box-shadow:0 1px 0 rgba(0,0,0,.25); }
#mgc-root .mgc-bar-in { max-width:1040px; margin:0 auto; padding:0 20px; height:52px; display:flex; align-items:center; gap:22px; }
#mgc-root .mgc-mark { color:#fff !important; text-decoration:none !important; font:800 21px/1 var(--mgc-sans); letter-spacing:-.02em; white-space:nowrap; }
#mgc-root .mgc-mark span { color:var(--mgc-maize); }
#mgc-root .mgc-nav { display:flex; gap:18px; overflow-x:auto; scrollbar-width:none; flex:1; min-width:0; }
#mgc-root .mgc-nav a { color:rgba(255,255,255,.82) !important; text-decoration:none !important; white-space:nowrap; padding:6px 0; }
#mgc-root .mgc-nav a:hover { color:var(--mgc-maize) !important; }
#mgc-root .mgc-tools { display:flex; align-items:center; gap:6px; }
#mgc-root .mgc-bar .mgc-btn { background:rgba(255,255,255,.1); color:#fff; border:0; }
#mgc-root .mgc-bar .mgc-btn:hover { background:rgba(255,255,255,.2); }
#mgc-root .mgc-search { margin:0 6px 0 0 !important; display:flex; }
#mgc-root .mgc-search > *:not(input):not(div), #mgc-root .mgc-search label, #mgc-root .mgc-search input[type="submit"], #mgc-root .mgc-search button { display:none !important; }
#mgc-root .mgc-search div { display:contents; }
#mgc-root .mgc-search input[type="search"], #mgc-root .mgc-search input[type="text"] { width:150px; height:30px; border:0; border-radius:6px; padding:0 10px; font:14px var(--mgc-sans); background:rgba(255,255,255,.14); color:#fff; outline:none; }
#mgc-root .mgc-search input::placeholder { color:rgba(255,255,255,.6); }
#mgc-root .mgc-search input:focus { background:#fff; color:#111; }

#mgc-root .mgc-btn { font:600 13px/1 var(--mgc-sans); padding:8px 10px; border-radius:6px; border:1px solid var(--mgc-rule); background:var(--mgc-paper); color:var(--mgc-soft); cursor:pointer; }
#mgc-root .mgc-btn:hover { color:var(--mgc-ink); }

/* column */
#mgc-root .mgc-col { max-width:700px; margin:0 auto; padding:48px 24px 120px; }
#mgc-root .mgc-msg { font:15px/1.5 var(--mgc-sans); background:var(--mgc-hl); border-radius:8px; padding:10px 14px; margin:0 0 24px; }
#mgc-root .mgc-msg * { all:revert; font:inherit; margin:0; }

#mgc-root .mgc-title { font:800 calc(40px + var(--mgc-step) * 2px)/1.12 var(--mgc-sans); letter-spacing:-.025em; margin:0 0 14px; color:var(--mgc-ink); text-wrap:balance; }
#mgc-root .mgc-byline { font:14px/1.4 var(--mgc-sans); color:var(--mgc-faint); display:flex; flex-wrap:wrap; gap:4px 0; margin:0 0 32px; }
#mgc-root .mgc-byline > * + *::before { content:"·"; margin:0 8px; color:var(--mgc-rule); }
#mgc-root .mgc-byline .mgc-author { color:var(--mgc-ink) !important; font-weight:600; text-decoration:none !important; }

/* prose */
#mgc-root .mgc-prose { overflow-wrap:break-word; }
#mgc-root .mgc-prose, #mgc-root .mgc-prose p, #mgc-root .mgc-prose li, #mgc-root .mgc-prose div, #mgc-root .mgc-prose span, #mgc-root .mgc-prose font { font-family:var(--mgc-serif) !important; color:inherit; background-image:none; }
#mgc-root .mgc-prose div, #mgc-root .mgc-prose section, #mgc-root .mgc-prose article { float:none !important; width:auto !important; max-width:100% !important; position:static !important; }
#mgc-root .mgc-prose p { margin:0 0 1.1em; }
#mgc-root .mgc-prose h1, #mgc-root .mgc-prose h2, #mgc-root .mgc-prose h3, #mgc-root .mgc-prose h4 { font-family:var(--mgc-sans) !important; line-height:1.25; letter-spacing:-.01em; margin:1.8em 0 .6em; color:var(--mgc-ink); }
#mgc-root .mgc-prose h1 { font-size:1.5em; } #mgc-root .mgc-prose h2 { font-size:1.3em; } #mgc-root .mgc-prose h3 { font-size:1.12em; } #mgc-root .mgc-prose h4 { font-size:1em; text-transform:uppercase; letter-spacing:.04em; color:var(--mgc-soft); }
#mgc-root a { color:var(--mgc-link); text-decoration-thickness:1px; text-underline-offset:2px; }
#mgc-root .mgc-prose a:hover { text-decoration-thickness:2px; }
#mgc-root .mgc-prose img, #mgc-root .mgc-prose video { max-width:100% !important; height:auto !important; border-radius:4px; display:block; margin:1.4em auto; float:none !important; }
#mgc-root .mgc-prose img[src*="emoticon"], #mgc-root .mgc-prose img[src*="smil"], #mgc-root .mgc-prose img[src*="emoji"] { display:inline; margin:0; vertical-align:middle; }
#mgc-root .mgc-prose blockquote { margin:1.4em 0; padding:.2em 0 .2em 1.1em; border-left:3px solid var(--mgc-maize); color:var(--mgc-soft); font-style:normal; background:none; }
#mgc-root .mgc-prose blockquote blockquote { border-left-color:var(--mgc-rule); }
#mgc-root .mgc-prose ul, #mgc-root .mgc-prose ol { padding-left:1.4em; margin:0 0 1.1em; }
#mgc-root .mgc-prose li { margin:.3em 0; }
#mgc-root .mgc-prose hr { border:0; border-top:1px solid var(--mgc-rule); margin:2.4em 0; }
#mgc-root .mgc-prose pre, #mgc-root .mgc-prose code { font:.85em/1.5 ui-monospace,SFMono-Regular,Menlo,monospace; background:var(--mgc-code); border-radius:4px; }
#mgc-root .mgc-prose code { padding:.1em .3em; } #mgc-root .mgc-prose pre { padding:12px 14px; overflow:auto; }
#mgc-root .mgc-prose .twitter-tweet, #mgc-root .mgc-prose blockquote.twitter-tweet { font:15px/1.5 var(--mgc-sans); border:1px solid var(--mgc-rule); border-radius:10px; padding:12px 16px; color:var(--mgc-ink); }
#mgc-root .mgc-video { position:relative; aspect-ratio:16/9; margin:1.4em 0; }
#mgc-root .mgc-video iframe { position:absolute; inset:0; width:100% !important; height:100% !important; border:0; border-radius:6px; }
#mgc-root .mgc-prose iframe { max-width:100%; }

/* tables: UFR charts, stats, depth charts */
#mgc-root .mgc-scroll { overflow-x:auto; margin:1.4em 0; -webkit-overflow-scrolling:touch; }
#mgc-root .mgc-prose table { border-collapse:collapse; font:13.5px/1.4 var(--mgc-sans); font-variant-numeric:tabular-nums; min-width:100%; width:auto !important; background:var(--mgc-paper); }
#mgc-root .mgc-prose th, #mgc-root .mgc-prose td { padding:6px 9px; border-bottom:1px solid var(--mgc-rule); text-align:left; vertical-align:top; font-family:var(--mgc-sans) !important; }
#mgc-root .mgc-prose th, #mgc-root .mgc-prose thead td { font-weight:700; color:var(--mgc-soft); border-bottom:2px solid var(--mgc-rule); white-space:nowrap; }
#mgc-root .mgc-prose td * { font-family:inherit !important; margin:0; }

#mgc-root .mgc-tags { display:flex; flex-wrap:wrap; gap:6px; margin:36px 0 0; }
#mgc-root .mgc-tags a { font:500 12.5px/1 var(--mgc-sans); padding:6px 10px; border-radius:999px; background:var(--mgc-code); color:var(--mgc-soft); text-decoration:none; }
#mgc-root .mgc-vote { margin:20px 0 0; font:14px var(--mgc-sans); }

/* lists */
#mgc-root .mgc-list { list-style:none; margin:0; padding:0; }
#mgc-root .mgc-item { padding:26px 0; border-bottom:1px solid var(--mgc-rule); }
#mgc-root .mgc-item:first-child { padding-top:0; }
#mgc-root .mgc-item.mgc-has-thumb { display:grid; grid-template-columns:1fr 132px; grid-template-rows:auto auto 1fr; column-gap:22px; }
#mgc-root .mgc-has-thumb > a:first-child { grid-column:2; grid-row:1 / span 3; }
#mgc-root .mgc-thumb { width:132px; height:96px; object-fit:cover; border-radius:6px; display:block; }
#mgc-root .mgc-item-title { display:block; font:750 23px/1.22 var(--mgc-sans); letter-spacing:-.015em; color:var(--mgc-ink) !important; text-decoration:none !important; text-wrap:balance; }
#mgc-root .mgc-item-title:hover { color:var(--mgc-link) !important; }
#mgc-root .mgc-item .mgc-byline { margin:8px 0 0; font-size:13px; }
#mgc-root .mgc-blurb { margin:10px 0 0; color:var(--mgc-soft); font-size:.88em; line-height:1.55; }
#mgc-root .mgc-topics .mgc-item { padding:14px 0; }
#mgc-root .mgc-topics .mgc-item-title { font-size:17px; font-weight:650; }
#mgc-root .mgc-topics .mgc-byline { margin-top:4px; }
#mgc-root .mgc-sticky .mgc-item-title::before { content:"Pinned"; font:700 10px/1 var(--mgc-sans); text-transform:uppercase; letter-spacing:.08em; background:var(--mgc-maize); color:var(--mgc-blue); padding:3px 6px; border-radius:3px; margin-right:8px; vertical-align:3px; }
#mgc-root .mgc-item.mgc-new .mgc-item-title::after { content:""; display:inline-block; width:7px; height:7px; border-radius:50%; background:var(--mgc-maize); margin-left:8px; vertical-align:middle; }

/* pager */
#mgc-root .mgc-pager { margin:36px 0 0; font:600 14px/1 var(--mgc-sans); }
#mgc-root .mgc-pager ul { list-style:none; display:flex; flex-wrap:wrap; gap:6px; padding:0; margin:0; justify-content:center; }
#mgc-root .mgc-pager li { margin:0; padding:0; display:block; }
#mgc-root .mgc-pager a, #mgc-root .mgc-pager li.pager-current, #mgc-root .mgc-pager .is-active, #mgc-root .mgc-pager .current { display:block; padding:9px 12px; border-radius:6px; border:1px solid var(--mgc-rule); background:var(--mgc-paper); text-decoration:none; color:var(--mgc-ink); }
#mgc-root .mgc-pager li.pager-current, #mgc-root .mgc-pager .is-active, #mgc-root .mgc-pager .current { background:var(--mgc-blue); color:#fff; border-color:var(--mgc-blue); }
#mgc-root .mgc-pager .is-active a { background:none; border:0; color:inherit; padding:0; }

/* comments */
#mgc-root .mgc-comments { margin:64px 0 0; padding-top:28px; border-top:2px solid var(--mgc-ink); }
#mgc-root .mgc-comments-head { display:flex; align-items:center; justify-content:space-between; margin:0 0 18px; }
#mgc-root .mgc-comments-head h2 { font:800 22px/1 var(--mgc-sans); margin:0; letter-spacing:-.01em; }
#mgc-root .mgc-c { position:relative; padding:14px 0 2px; font-size:calc(var(--mgc-fs) * .9); }
#mgc-root .mgc-dup { display:none !important; }
#mgc-root .mgc-c.mgc-depth-0 { border-top:1px solid var(--mgc-rule); }
#mgc-root .mgc-comments-head + .mgc-c { border-top:0; }
#mgc-root .mgc-kids { margin-left:13px; padding-left:15px; border-left:2px solid var(--mgc-rule); }
#mgc-root .mgc-kids:empty { display:none; }
#mgc-root .mgc-kids .mgc-kids { margin-left:2px; }
#mgc-root .mgc-c-head { display:flex; align-items:baseline; gap:10px; font:13.5px/1.3 var(--mgc-sans); margin:0 0 6px; }
#mgc-root .mgc-c-head .mgc-author { color:var(--mgc-ink) !important; font-weight:700; text-decoration:none !important; }
#mgc-root .mgc-score { font-weight:700; color:var(--mgc-soft); font-variant-numeric:tabular-nums; }
#mgc-root .mgc-when { color:var(--mgc-faint) !important; text-decoration:none !important; font-size:12.5px; }
#mgc-root .mgc-when:hover { text-decoration:underline !important; }
#mgc-root .mgc-fold { width:16px; height:16px; flex:none; align-self:center; padding:0; border:1px solid var(--mgc-rule); border-radius:4px; background:var(--mgc-paper); cursor:pointer; position:relative; }
#mgc-root .mgc-fold::before { content:""; position:absolute; left:3px; right:3px; top:6.5px; height:1.5px; background:var(--mgc-faint); }
#mgc-root .mgc-folded > .mgc-c-head .mgc-fold::after { content:""; position:absolute; top:3px; bottom:3px; left:6.5px; width:1.5px; background:var(--mgc-faint); }
#mgc-root .mgc-folded > .mgc-c-body, #mgc-root .mgc-folded > .mgc-c-foot, #mgc-root .mgc-folded > .mgc-kids { display:none; }
#mgc-root .mgc-folded > .mgc-c-head { opacity:.6; }
#mgc-root .mgc-c-body { line-height:1.6; }
#mgc-root .mgc-c-body p { margin:0 0 .75em; }
#mgc-root .mgc-c-body > :last-child { margin-bottom:0; }
#mgc-root .mgc-c-body img { margin:.8em 0; }
#mgc-root .mgc-c.mgc-new > .mgc-c-head::after { content:"new"; font:700 10px/1 var(--mgc-sans); text-transform:uppercase; letter-spacing:.08em; color:var(--mgc-blue); background:var(--mgc-maize); padding:3px 5px; border-radius:3px; }
#mgc-root .mgc-c.mgc-target > .mgc-c-body { background:var(--mgc-hl); box-shadow:0 0 0 8px var(--mgc-hl); border-radius:2px; }
#mgc-root .mgc-c-foot { font:12.5px/1 var(--mgc-sans); margin:8px 0 6px; display:flex; flex-wrap:wrap; align-items:center; gap:12px; color:var(--mgc-faint); }
#mgc-root .mgc-c-foot ul { display:flex; gap:12px; list-style:none; margin:0; padding:0; }
#mgc-root .mgc-c-foot li { margin:0; padding:0; display:block; }
#mgc-root .mgc-c-foot a { color:var(--mgc-faint) !important; text-decoration:none !important; font-weight:600; }
#mgc-root .mgc-c-foot a:hover { color:var(--mgc-link) !important; }
#mgc-root .mgc-c:hover > .mgc-c-foot a { color:var(--mgc-soft) !important; }

/* comment form */
#mgc-root .mgc-reply-head { font:800 18px/1 var(--mgc-sans); margin:48px 0 14px; }
#mgc-root .mgc-form, #mgc-root .mgc-generic form { font:15px/1.5 var(--mgc-sans); }
#mgc-root .mgc-form label, #mgc-root .mgc-generic form label { display:block; font-weight:600; font-size:13px; margin:0 0 4px; color:var(--mgc-soft); }
#mgc-root .mgc-form textarea, #mgc-root .mgc-form input[type="text"], #mgc-root .mgc-form input[type="email"],
#mgc-root .mgc-generic input[type="text"], #mgc-root .mgc-generic input[type="password"], #mgc-root .mgc-generic input[type="email"], #mgc-root .mgc-generic textarea {
  width:100% !important; max-width:100%; font:16px/1.5 var(--mgc-sans); padding:10px 12px; border:1px solid var(--mgc-rule); border-radius:8px; background:var(--mgc-paper); color:var(--mgc-ink); }
#mgc-root .mgc-form textarea { min-height:160px; }
#mgc-root .mgc-form textarea:focus, #mgc-root .mgc-form input:focus, #mgc-root .mgc-generic input:focus, #mgc-root .mgc-generic textarea:focus { outline:2px solid var(--mgc-maize); outline-offset:1px; border-color:transparent; }
#mgc-root .mgc-form input[type="submit"], #mgc-root .mgc-form button, #mgc-root .mgc-generic input[type="submit"], #mgc-root .mgc-generic button[type="submit"] {
  font:700 14px/1 var(--mgc-sans); padding:11px 18px; border-radius:8px; border:0; background:var(--mgc-blue); color:#fff; cursor:pointer; margin:12px 8px 0 0; }
#mgc-root .mgc-form input[value*="review" i], #mgc-root .mgc-form input[value*="preview" i] { background:var(--mgc-code); color:var(--mgc-ink); }
#mgc-root .mgc-form .description, #mgc-root .mgc-form .filter-wrapper, #mgc-root .mgc-form .filter-help, #mgc-root .mgc-form .filter-guidelines { font-size:12.5px; color:var(--mgc-faint); }
#mgc-root .mgc-form > div > *, #mgc-root .mgc-form .form-item { margin:0 0 14px; }

@media (max-width: 720px) {
  #mgc-root .mgc-bar-in { gap:14px; padding:0 14px; }
  #mgc-root .mgc-search, #mgc-root .mgc-tools .mgc-btn[title*="text"] { display:none !important; }
  #mgc-root .mgc-col { padding:28px 18px 80px; }
  #mgc-root .mgc-title { font-size:calc(30px + var(--mgc-step) * 2px); }
  #mgc-root { --mgc-fs: calc(18px + var(--mgc-step) * 1.5px); }
  #mgc-root .mgc-item.mgc-has-thumb { grid-template-columns:1fr 88px; column-gap:14px; }
  #mgc-root .mgc-thumb { width:88px; height:68px; }
  #mgc-root .mgc-item-title { font-size:19px; }
  #mgc-root .mgc-blurb { display:none; }
  #mgc-root .mgc-kids { margin-left:7px; padding-left:10px; }
}
@media print {
  #mgc-root .mgc-bar, #mgc-root .mgc-c-foot, #mgc-root .mgc-fold, #mgc-root .mgc-form, #mgc-root .mgc-reply-head { display:none !important; }
}
`;
    var st = doc.createElement('style');
    st.id = 'mgc-style';
    st.textContent = css;
    doc.head.appendChild(st);
  }
})();

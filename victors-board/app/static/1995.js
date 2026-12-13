// The 1995 home page's furniture: the marquees, the dance line, the hit
// counter, the badges, the sparkles. Loaded only for a visitor who found /1995.
(function () {
  var here = document.currentScript.src.replace(/1995\.js.*$/, "");
  var root = document.documentElement;
  function on() { return root.dataset.theme === "1995"; }
  var hits = 1, greeted = true;
  try {
    hits = (parseInt(localStorage.getItem("y95hits"), 10) || 0) + 1;
    localStorage.setItem("y95hits", hits);
    greeted = !!sessionStorage.getItem("y95hello");
    sessionStorage.setItem("y95hello", "1");
  } catch (e) {}
  var count = ("000000" + hits).slice(-6);
  var flag = '<img class="y95-flag" src="' + here + 'goblu-banner.gif" width="40" height="40" alt="">';

  function el(html) {
    var d = document.createElement("div");
    d.innerHTML = html;
    return d.firstElementChild;
  }

  function build() {
    var chat = document.body.classList.contains("chat-page");
    var links = [];
    var top = el(
      '<div class="y95 y95-top">' +
      '<marquee scrollamount="7">~*~*~ WELCOME TO THE VICTORS HOME PAGE!!! ~*~*~ GO BLUE ~*~*~ ' +
      'you are visitor number ' + count + ' ~*~*~ THIS PAGE IS UNDER CONSTRUCTION ~*~*~ ' +
      'dont forget to sign the guestbook ~*~*~ HAIL ~*~*~</marquee>' +
      '<div class="y95-stripe"></div>' +
      '<div class="y95-line" role="img" aria-label="the dance"></div>' +
      '<div class="y95-sign">UNDER CONSTRUCTION</div>' +
      '<div class="y95-stripe"></div>' +
      '<p><span class="y95-hot y95-blink">NEW!</span> ' +
      '<a href="#" class="y95-midi">victors.mid</a> &nbsp;|&nbsp; ' +
      '<a href="/1995">click here to return to 2026</a></p>' +
      '</div>');
    document.body.insertBefore(top, document.body.firstChild);

    var bottom = el(
      '<div class="y95 y95-bottom">' +
      '<div class="y95-rainbow"></div>' +
      '<marquee class="y95-bounce" behavior="alternate" scrollamount="9">' + flag + ' HAIL! ' + flag + '</marquee>' +
      '<p>' + flag + ' You are visitor number <span class="y95-counter">' + count + '</span> ' + flag + '</p>' +
      '<p><img class="y95-solo" src="' + here + '1995-dance.gif" width="120" height="213" alt="the dance"></p>' +
      '<p>[ <a href="/links">&lt;&lt; prev</a> | The Michigan Webring | <a href="/links">next &gt;&gt;</a> ]</p>' +
      '<p><a href="/guestbook">Sign my guestbook!</a></p>' +
      '<p class="y95-badges"><span>Netscape Now! 3.0</span><span>800 x 600</span>' +
      '<span>Made with Notepad</span><span>Cool Site of the Day</span>' +
      '<span>Free Speech Online</span><span>Powered by GeoCities</span></p>' +
      '<p class="y95-addr">http://www.geocities.com/Colosseum/Sideline/1817/</p>' +
      '<marquee direction="right" scrollamount="5">thank you for visiting ~*~ come back soon ~*~ ' +
      'tell your friends ~*~ this page looks best with your monitor set to 256 colors ~*~</marquee>' +
      '<p>Last updated: 12/11/95 &nbsp; <a href="/1995">return to 2026</a></p>' +
      '</div>');
    // above the countdown and the footer, which belong together
    var footer = document.getElementById("countdown") || document.querySelector(".footer");
    if (footer) footer.parentNode.insertBefore(bottom, footer);
    else document.body.appendChild(bottom);
    // the left-hand frame: the page's own links, stacked in a column that never moves
    var items = "", seen = {};
    var rows = [].slice.call(document.querySelectorAll(".nav-row a")).concat([].slice.call(document.querySelectorAll(".links-row a")));
    rows.forEach(function (a) {
      var text = a.textContent.replace(/\s+/g, " ").trim(), href = a.getAttribute("href");
      if (!text || !href || href === "#" || /^\d+$/.test(text) || seen[href]) return;
      seen[href] = 1;
      items += "<li></li>";
      links.push([text, href]);
    });
    var side = el(
      '<div class="y95 y95-side">' +
      '<p class="y95-side-head">Menu</p><ul>' + items +
      '<li><a href="/receipts">Receipts</a></li><li><a href="/stats">Stats</a></li>' +
      '<li><a href="/guestbook">Guestbook</a></li><li><a href="/1995">Return to 2026</a></li></ul>' +
      '<p><img src="' + here + '1995-dance.gif" width="100" alt="the dance"></p>' +
      '<p><span class="y95-counter">' + count + '</span></p>' +
      '<p><small>This site uses FRAMES.<br>Get a browser that supports them.</small></p>' +
      '</div>');
    // the labels go in as text, never as markup
    [].forEach.call(side.querySelectorAll("li:empty"), function (li, i) {
      var a = document.createElement("a");
      a.textContent = links[i][0];
      a.href = links[i][1];
      li.appendChild(a);
    });
    document.body.appendChild(side);

    // on a phone, one dancer in the corner that never leaves
    document.body.appendChild(el('<img class="y95 y95-corner" src="' + here + '1995-dance.gif" width="66" alt="">'));

    // the "MIDI": the fight song the board already carries, on a tap
    var song = null;
    top.querySelector(".y95-midi").addEventListener("click", function (e) {
      e.preventDefault();
      if (!song) song = new Audio(here + "victors.mp3");
      if (song.paused) { var p = song.play(); if (p && p.catch) p.catch(function () {}); }
      else song.pause();
    });

    // the tab's title crawls, the way the status bar used to (the chat room keeps its own)
    if (!chat) {
      var plain = document.title, crawl = "~*~ WELCOME TO THE VICTORS HOME PAGE ~*~ GO BLUE ~*~ ", at = 0;
      setInterval(function () {
        if (!on()) { document.title = plain; return; }
        at = (at + 1) % crawl.length;
        document.title = crawl.slice(at) + crawl.slice(0, at);
      }, 300);
    }

    // one welcome a visit, the way a home page said hello
    if (!greeted && !chat) {
      setTimeout(function () {
        if (on()) alert("Welcome to The Victors Home Page!!!\n\nYou are visitor number " + count +
                        ".\n\nThis site is best viewed with Netscape Navigator 3.0.");
      }, 600);
    }
  }

  // sparkles after the pointer, or the finger
  var last = 0, marks = ["*", "+", "✦", "·"], inks = ["#ffff00", "#ff66ff", "#00ffff", "#00ff00", "#ffffff"];
  function spark(x, y) {
    var now = Date.now();
    if (!on() || now - last < 45 || !document.body) return;
    last = now;
    var s = document.createElement("span");
    s.className = "y95-spark";
    s.textContent = marks[now % marks.length];
    s.style.color = inks[(now >> 3) % inks.length];
    s.style.left = (x + 6) + "px";
    s.style.top = (y + 6) + "px";
    document.body.appendChild(s);
    setTimeout(function () { s.remove(); }, 700);
  }
  document.addEventListener("mousemove", function (e) { spark(e.clientX, e.clientY); });
  document.addEventListener("touchmove", function (e) {
    if (e.touches[0]) spark(e.touches[0].clientX, e.touches[0].clientY);
  }, { passive: true });

  if (document.body) build();
  else document.addEventListener("DOMContentLoaded", build);
})();

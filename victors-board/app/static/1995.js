// The 1995 home page's furniture: the marquee, the dance line, the hit
// counter, the badges. Loaded only for a visitor who found /1995.
(function () {
  var here = document.currentScript.src.replace(/1995\.js.*$/, "");
  var hits = 1;
  try {
    hits = (parseInt(localStorage.getItem("y95hits"), 10) || 0) + 1;
    localStorage.setItem("y95hits", hits);
  } catch (e) {}
  var count = ("000000" + hits).slice(-6);

  function el(html) {
    var d = document.createElement("div");
    d.innerHTML = html;
    return d.firstElementChild;
  }

  function build() {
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
      '<p>You are visitor number <span class="y95-counter">' + count + '</span></p>' +
      '<p><img class="y95-solo" src="' + here + '1995-dance.gif" width="120" height="213" alt="the dance"></p>' +
      '<p>[ <a href="/links">&lt;&lt; prev</a> | The Michigan Webring | <a href="/links">next &gt;&gt;</a> ]</p>' +
      '<p><a href="/post">Sign my guestbook!</a></p>' +
      '<p class="y95-badges"><span>Best viewed with Netscape Navigator 3.0</span>' +
      '<span>800 x 600</span><span>Made with Notepad</span></p>' +
      '<p>Last updated: 12/11/95 &nbsp; <a href="/1995">return to 2026</a></p>' +
      '</div>');
    // above the countdown and the footer, which belong together
    var footer = document.getElementById("countdown") || document.querySelector(".footer");
    if (footer) footer.parentNode.insertBefore(bottom, footer);
    else document.body.appendChild(bottom);

    // the "MIDI": the fight song the board already carries, on a tap
    var song = null;
    top.querySelector(".y95-midi").addEventListener("click", function (e) {
      e.preventDefault();
      if (!song) song = new Audio(here + "victors.mp3");
      if (song.paused) { var p = song.play(); if (p && p.catch) p.catch(function () {}); }
      else song.pause();
    });
  }

  if (document.body) build();
  else document.addEventListener("DOMContentLoaded", build);
})();

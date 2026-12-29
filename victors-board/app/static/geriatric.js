// The whiteboard, the button for Rich, and the way back up. Loaded only for
// a visitor who found /geriatric.
(function () {
  function add(parent, tag, text, cls) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text) e.textContent = text;
    parent.appendChild(e);
    return e;
  }
  function line(sign, before, strong, after) {
    var p = add(sign, "p");
    p.appendChild(document.createTextNode(before + " "));
    add(p, "b", strong);
    if (after) p.appendChild(document.createTextNode(after));
    return p;
  }

  function build() {
    if (document.body.classList.contains("chat-page")) return;
    var top = document.createElement("div");
    top.className = "old old-top";
    var sign = add(top, "div", "", "old-sign");
    document.body.insertBefore(top, document.body.firstChild);

    fetch("/geriatric/sign").then(function (r) { return r.json(); }).then(function (d) {
      line(sign, "TODAY IS", d.day);
      line(sign, "THE YEAR IS", d.year);
      line(sign, "THE COACH IS", "DICKERT");
      d.games.forEach(function (g) {
        var p = line(sign, g.team, g.when, g.opponent);
        add(p, "span", g.where, "old-where");
      });
      line(sign, "SUPPER IS AT", "4:30");
      if (d.late) line(sign, "IT IS", "PAST YOUR BEDTIME");
    }).catch(function () { line(sign, "ASK SOMEONE", "WHAT DAY IT IS"); });

    // the page's own handler plays the sound for anything marked data-fart
    add(top, "button", "RICH, WAKE UP").setAttribute("data-fart", "");

    var bottom = document.createElement("div");
    bottom.className = "old old-bottom";
    add(bottom, "button", "HELP, I'M LOST").addEventListener("click", function () { window.scrollTo(0, 0); });
    add(bottom, "p", "That's enough computer for today.");
    add(bottom, "a", "I am not old").href = "/geriatric";
    var foot = document.getElementById("countdown") || document.querySelector(".footer");
    if (foot) foot.parentNode.insertBefore(bottom, foot);
    else document.body.appendChild(bottom);
  }

  if (document.body) build();
  else document.addEventListener("DOMContentLoaded", build);
})();

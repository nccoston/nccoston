// Live voice on top of the chat room.
//
// An admin opens voice by coming in, and it stays open until an admin
// closes it (or the room is cleared). Then whoever is talking reaches
// everyone in chat on their own. A phone may refuse to play sound on a page
// nobody has tapped yet; then the page says "tap anywhere to hear" and the
// next tap, anywhere, starts it. Talking is opt-in:
// "talk" asks for the mic; "mute" keeps you in but silent; "leave" drops
// you out and keeps you out until you tap back in. When no admin is in
// voice, members don't see the word at all.
//
// Audio goes through Cloudflare's relay; this page only ever talks to the
// board, which brokers the relay sessions. Nothing is recorded anywhere.
// One connection to listen on, one negotiation at a time; the mic, when
// you talk, gets a connection of its own that only ever sends (an iPhone
// that pulled talkers first could add a mic to that connection and send
// nothing).
(function () {
  var el = document.getElementById("voice");
  if (!el || !window.RTCPeerConnection) return;
  // the servers every connection uses: STUN alone, or STUN plus a TURN
  // relay with credentials when the board has a key for one
  var ICE = [];
  try { ICE = JSON.parse(el.getAttribute("data-ice") || "[]"); } catch (e) { ICE = []; }
  var ADMIN = el.getAttribute("data-admin") === "1";
  var pc = null, mic = null, micTrack = null;
  var pub = null;             // the mic's own connection to the relay
  var state = "off";          // off | in | talking | muted
  // speaker off: still in the room, hearing nothing. Remembered on the
  // device, so a tap on Sound off holds across visits until Sound on.
  var quiet = false;
  try { quiet = localStorage.getItem("voiceSound") === "off"; } catch (e) {}
  var joining = false;        // between the tap and the board's answer
  var auto = false;           // we joined on our own, to listen
  var optedOut = false;       // they tapped leave: stay out until they tap in
  var note = null, noteUntil = 0;   // a few words beside the count, for a while
  var warn = null;            // a standing warning about your own mic
  var watcher = null;         // the timer that reads the mic connection's stats
  var lock = null;            // the screen wake lock while in voice
  var quietSince = null;      // when the talking stopped, for auto-listeners
  var seen = {};              // "sid|track" -> true, tracks we've pulled
  var byMid = {};             // relay mid -> "sid|track"
  var audio = {};             // "sid|track" -> <audio>
  var lastEpoch = null, lastVoice = null;
  var chain = Promise.resolve();
  var leaving = Promise.resolve();   // the last leave's request, so a rejoin lands after it
  var lastPull = null, lastErr = null;   // for the admin's voice check
  var sounds = document.createElement("div");
  sounds.id = "voice-sounds";
  document.body.appendChild(sounds);

  document.addEventListener("pointerdown", replay, true);
  document.addEventListener("keydown", replay, true);

  function post(path, fields) {
    var body = new FormData();
    Object.keys(fields || {}).forEach(function (k) { body.append(k, fields[k]); });
    return fetch(path, { method: "POST", body: body }).then(function (r) { return r.json(); });
  }
  function queue(fn) {
    chain = chain.then(fn, fn).catch(function () {});
    return chain;
  }

  // --- the words beside the count
  function link(id, text, fn) {
    var a = document.createElement("a");
    a.href = "#"; a.id = id; a.textContent = text;
    a.addEventListener("click", function (e) { e.preventDefault(); fn(); });
    return a;
  }
  function say(text, forHowLong) {
    note = text; noteUntil = Date.now() + (forHowLong || 4000);
    draw();
    if (forHowLong !== Infinity) setTimeout(draw, (forHowLong || 4000) + 50);
  }
  function draw() {
    el.textContent = "";
    var v = lastVoice || {};
    var who = v.talking || [];
    var show = state !== "off" || ADMIN || v.open;
    if (!show) { el.hidden = true; return; }
    el.hidden = false;
    el.appendChild(document.createTextNode(" · "));
    if (state === "off") {
      el.appendChild(link("voice-join", v.count ? "🎧 Join voice (" + v.count + ")" : "🎧 Join voice", join));
      if (ADMIN && v.open) {
        el.appendChild(document.createTextNode(" \u00B7 "));
        el.appendChild(link("voice-close", "close voice", closeVoice));
      }
    } else {
      // like a phone call: what you are, then what you can do. The status
      // is a word; the buttons are verbs. The speaker is apart from the mic:
      // sound off keeps you in the room hearing nothing, for a work call.
      var ic = document.createElement("span");
      ic.id = "voice-icon";
      ic.textContent = state === "talking" ? "🎙" : state === "muted" ? "🔇" : quiet ? "🔈" : "🎧";
      el.appendChild(ic);
      var st = document.createElement("span");
      st.id = "voice-state";
      st.textContent = " " + (state === "talking" ? "Live" : state === "muted" ? "Muted" : quiet ? "Sound off" : "Listening");
      el.appendChild(st);
      el.appendChild(document.createTextNode(" · "));
      if (state === "in") el.appendChild(link("voice-talk", "Talk", talk));
      if (state === "talking") el.appendChild(link("voice-mute", "Mute", mute));
      if (state === "muted") el.appendChild(link("voice-talk", "Unmute", unmute));
      el.appendChild(document.createTextNode(" · "));
      el.appendChild(link("voice-sound", quiet ? "Sound on" : "Sound off", toggleSound));
      el.appendChild(document.createTextNode(" · "));
      el.appendChild(link("voice-leave", "Leave", leave));
    }
    if (warn && (state === "talking" || state === "muted")) {
      var wn = document.createElement("span");
      wn.id = "voice-warn"; wn.textContent = " \u26A0 " + warn;
      el.appendChild(wn);
    }
    if (who.length) {
      var w = document.createElement("span");
      w.id = "voice-who";
      w.textContent = " 🎙 " + who.join(", ");
      el.appendChild(w);
    }
    if (note && Date.now() < noteUntil) {
      var n = document.createElement("span");
      n.className = "hint"; n.textContent = " " + note;
      el.appendChild(n);
    }
  }

  function connection() {
    if (pc) return pc;
    pc = new RTCPeerConnection({ iceServers: ICE });
    var mine = pc;
    // a listening connection that fails is rebuilt on the spot, with
    // everyone who is talking pulled onto a fresh relay session
    pc.onconnectionstatechange = function () {
      if (mine === pc && mine.connectionState === "failed" && state !== "off") pull((lastVoice && lastVoice.tracks) || [], true);
    };
    pc.ontrack = function (e) {
      var key = byMid[e.transceiver && e.transceiver.mid];
      var a = document.createElement("audio");
      a.autoplay = true;
      a.muted = quiet;
      a.setAttribute("playsinline", "");
      a.srcObject = (e.streams && e.streams[0]) || new MediaStream([e.track]);
      // a phone pauses playing sounds when the mic opens, a call comes in,
      // or headphones switch modes; a paused sound that is still ours plays again
      a.addEventListener("pause", function () {
        setTimeout(function () { if (a.parentNode && a.paused && !a.hasAttribute("data-blocked")) play(a); }, 300);
      });
      sounds.appendChild(a);
      if (key) audio[key] = a;
      play(a);
    };
    return pc;
  }
  // and every couple of seconds, in case the pause came with no event
  function resume() {
    var all = sounds.querySelectorAll("audio");
    for (var i = 0; i < all.length; i++) {
      if (all[i].paused && !all[i].hasAttribute("data-blocked")) play(all[i]);
    }
  }
  setInterval(function () { if (state !== "off") resume(); }, 2000);
  // a phone may refuse to play until the page is touched; the next touch retries
  function play(a) {
    var p = a.play();
    if (p && p.catch) p.catch(function () { a.setAttribute("data-blocked", "1"); say("tap anywhere to hear", Infinity); });
  }
  function replay() {
    var blocked = sounds.querySelectorAll("audio[data-blocked]");
    if (!blocked.length) return;
    for (var i = 0; i < blocked.length; i++) { blocked[i].removeAttribute("data-blocked"); play(blocked[i]); }
    if (noteUntil === Infinity) { note = null; noteUntil = 0; draw(); }
  }

  // --- listening: pull whoever is talking into our session
  // fresh: start the listening side over (the relay lost our session, or our
  // connection failed); the board answers with everyone who is talking
  function resetListen() {
    if (pc) { try { pc.close(); } catch (e) {} }
    pc = null; seen = {}; byMid = {}; audio = {};
    sounds.textContent = "";
  }
  function pull(tracks, fresh) {
    return queue(function () {
      var want = fresh ? tracks.slice() : tracks.filter(function (t) { return !seen[t.sid + "|" + t.track]; });
      if (!want.length || state === "off") return;
      if (!fresh) want.forEach(function (t) { seen[t.sid + "|" + t.track] = true; });
      var c = connection();
      return post("/chat/voice/pull", { tracks: JSON.stringify(want), fresh: fresh ? "1" : "0" }).then(function (d) {
        lastPull = { ok: !!d.ok, offer: !!(d.sdp && d.type === "offer"), tracks: (d.tracks || []).length, error: d.error || null, fresh: !!d.fresh };
        if (c !== pc) return;   // we left (and maybe came back) while this was in flight: not ours any more
        if (!d.ok) { if (!fresh) want.forEach(function (t) { delete seen[t.sid + "|" + t.track]; }); return; }
        if (d.fresh) {
          resetListen();
          c = connection();
          (d.tracks || []).forEach(function (t) { seen[t.sid + "|" + t.track] = true; });
        }
        (d.tracks || []).forEach(function (t) { if (t.mid != null) byMid[t.mid] = t.sid + "|" + t.track; });
        if (!d.sdp || d.type !== "offer") { lastErr = "pull came back without an offer"; return; }
        return c.setRemoteDescription({ type: "offer", sdp: d.sdp })
          .then(function () { return c.createAnswer(); })
          .then(function (a) { return c.setLocalDescription(a); })
          .then(function () { if (c === pc) return post("/chat/voice/answer", { sdp: c.localDescription.sdp }); })
          .catch(function (e) { lastErr = "pull: " + (e && e.message || e); });
      });
    });
  }
  function drop(key) {
    delete seen[key];
    if (audio[key]) { sounds.removeChild(audio[key]); delete audio[key]; }
  }

  // --- the taps
  function join(byItself) {
    if (state !== "off") return;
    state = "in"; joining = true; auto = !!byItself; optedOut = false; draw();
    connection();
    keepAwake();
    queue(function () {
      return leaving.then(function () { return post("/chat/voice/join"); }).then(function (d) {
        joining = false;
        if (!d.ok) { hangup(); say(d.error || "voice is not available"); return; }
        if (lastVoice) pull(lastVoice.tracks || []);
      }, function () { joining = false; hangup(); say("voice is not available"); });
    });
  }
  function talk() {
    if (state !== "in") return;
    var md = navigator.mediaDevices;
    if (!md || !md.getUserMedia) { say("no mic"); return; }
    md.getUserMedia({ audio: true }).then(function (stream) {
      mic = stream; micTrack = stream.getAudioTracks()[0];
      resume();   // opening the mic can stop the room's sound on a phone
      if (pub) { try { pub.close(); } catch (e) {} }
      var c = pub = new RTCPeerConnection({ iceServers: ICE });
      var tx = c.addTransceiver(micTrack, { direction: "sendonly" });
      // run the whole exchange in the queue, and find out if it failed:
      // the queue swallows errors so the room keeps working
      var failed = null;
      return queue(function () {
        return c.createOffer()
          .then(function (o) { return c.setLocalDescription(o); })
          .then(function () { return post("/chat/voice/publish", { sdp: c.localDescription.sdp, mid: tx.mid }); })
          .then(function (d) {
            if (!d.ok) { throw new Error(d.error || "the relay did not take the mic"); }
            return c.setRemoteDescription({ type: "answer", sdp: d.sdp });
          })
          .then(function () { state = "talking"; auto = false; watchMic(c); draw(); resume(); })
          .catch(function (e) { failed = e; });
      }).then(function () {
        if (!failed) return;
        try { c.close(); } catch (e) {}
        if (pub === c) pub = null;
        if (mic) { mic.getTracks().forEach(function (t) { t.stop(); }); mic = null; micTrack = null; }
        state = "in";
        say("couldn't go live: " + (failed.message || failed));
      });
    }).catch(function () {
      if (mic) { mic.getTracks().forEach(function (t) { t.stop(); }); mic = null; micTrack = null; }
      say("mic blocked");
    });
  }
  // --- knowing your mic works
  //
  // The relay connection's own stats say two things: whether packets are
  // leaving (the connection is alive) and how loud the mic is (the car's
  // hands-free mic, handed to the page but never switched on, reads as
  // silence). The 🎙 lights while you're audibly talking; a standing warning
  // appears if nothing leaves for six seconds, or the mic has been silent
  // for half a minute while unmuted. And if the phone takes the mic away
  // (a call, the lock screen, the car) the board stops listing you as
  // talking instead of lying to the room.
  function silentMs() { return parseInt(el.getAttribute("data-silent"), 10) || 30000; }
  function watchMic(c) {
    stopWatching();
    var lastPackets = -1, stillSince = Date.now(), lastSpoke = Date.now();
    watcher = setInterval(function () {
      if (pub !== c || !c.getStats) return;
      c.getStats().then(function (report) {
        var packets = null, level = null;
        report.forEach(function (st) {
          if (st.type === "outbound-rtp" && st.kind === "audio" && typeof st.packetsSent === "number") packets = st.packetsSent;
          if (st.type === "media-source" && st.kind === "audio" && typeof st.audioLevel === "number") level = st.audioLevel;
        });
        var now = Date.now();
        if (packets !== null && packets !== lastPackets) { lastPackets = packets; stillSince = now; }
        if (level !== null && level > 0.02 && state === "talking") lastSpoke = now;
        if (state !== "talking") lastSpoke = now;   // muted: silence is the point
        var ic = document.getElementById("voice-icon");
        if (ic) ic.classList.toggle("speaking", state === "talking" && now - lastSpoke < 700);
        var was = warn;
        warn = (packets !== null && now - stillSince > 6000) ? "your mic isn't getting through"
             : (level !== null && now - lastSpoke > silentMs()) ? "your mic is silent"
             : null;
        if (warn !== was) draw();
      }).catch(function () {});
    }, 1000);
    if (micTrack) {
      micTrack.onended = micGone;
      micTrack.onmute = function () { if (state === "talking") { warn = "your mic was paused by the phone"; draw(); } };
      micTrack.onunmute = function () { if (warn === "your mic was paused by the phone") { warn = null; draw(); } };
    }
  }
  function stopWatching() {
    if (watcher) clearInterval(watcher);
    watcher = null; warn = null;
    var ic = document.getElementById("voice-icon");
    if (ic) ic.classList.remove("speaking");
  }
  function micGone() {
    if (state !== "talking" && state !== "muted") return;
    stopWatching();
    if (pub) { try { pub.close(); } catch (e) {} }
    pub = null; mic = null; micTrack = null;
    state = "in";
    post("/chat/voice/talking", { on: "0" });
    say("mic stopped \u2014 tap Talk");
  }

  // --- the screen stays on while you're in voice (a locked phone has no mic
  // and, on an iPhone, no sound either); the lock goes when you leave
  function keepAwake() {
    if (!navigator.wakeLock || lock || document.hidden) return;
    navigator.wakeLock.request("screen").then(function (l) {
      lock = l;
      l.addEventListener("release", function () { lock = null; });
    }).catch(function () {});
  }
  function letSleep() {
    if (lock) { var l = lock; lock = null; try { l.release(); } catch (e) {} }
  }
  document.addEventListener("visibilitychange", function () {
    if (!document.hidden && state !== "off") { keepAwake(); resume(); }
  });

  function toggleSound() {
    quiet = !quiet;
    try { localStorage.setItem("voiceSound", quiet ? "off" : "on"); } catch (e) {}
    var all = sounds.querySelectorAll("audio");
    for (var i = 0; i < all.length; i++) all[i].muted = quiet;
    draw();
    say(quiet ? "sound off \u2014 you're still in the room" : "sound on");
  }
  function mute() {
    if (state !== "talking" || !micTrack) return;
    micTrack.enabled = false; state = "muted"; draw();
    post("/chat/voice/talking", { on: "0" });
  }
  function unmute() {
    if (state !== "muted" || !micTrack) return;
    micTrack.enabled = true; state = "talking"; draw();
    post("/chat/voice/talking", { on: "1" });
  }
  function hangup() {
    if (mic) { mic.getTracks().forEach(function (t) { t.stop(); }); }
    mic = null; micTrack = null;
    if (pc) { try { pc.close(); } catch (e) {} }
    if (pub) { try { pub.close(); } catch (e) {} }
    pc = null; pub = null; seen = {}; byMid = {}; audio = {};
    sounds.textContent = "";
    stopWatching(); letSleep();
    lastPull = null; lastErr = null;
    state = "off"; auto = false; quietSince = null;
    if (noteUntil === Infinity) { note = null; noteUntil = 0; }
  }
  function closeVoice() {
    if (!ADMIN || !confirm("Close voice for everyone?")) return;
    hangup(); draw();
    post("/chat/voice/close");
  }
  function leave(byItself) {
    if (state === "off") return;
    hangup();
    if (!byItself) optedOut = true;
    draw();
    leaving = post("/chat/voice/leave").catch(function () {});
  }

  // --- the page tells the board what it sees, for the admin's voice check
  setInterval(function () {
    if (state === "off") return;
    post("/chat/voice/status", { s: JSON.stringify({
      state: state, auto: auto,
      pc: pc ? pc.connectionState + "/" + pc.iceConnectionState : null,
      pub: pub ? pub.connectionState + "/" + pub.iceConnectionState : null,
      pulled: Object.keys(seen).length, sounds: sounds.children.length,
      blocked: sounds.querySelectorAll("audio[data-blocked]").length,
      paused: Array.prototype.filter.call(sounds.querySelectorAll("audio"), function (a) { return a.paused; }).length,
      warn: warn, last: lastPull ? JSON.stringify(lastPull) : null, err: lastErr,
      hidden: document.hidden, ua: navigator.userAgent.slice(0, 100)
    }) }).catch(function () {});
  }, 5000);
  window.addEventListener("pagehide", function () {
    if (state !== "off" && navigator.sendBeacon) navigator.sendBeacon("/chat/voice/leave");
  });

  // --- every chat poll brings the room's voice picture
  // One-touch launch: /chat?voice=talk opens the page already in voice
  // and talking (an admin opens voice by arriving; a member needs it open).
  // Saved to a phone's home screen, that's the whole lift: tap the icon,
  // talk. The mic prompt shows once unless the phone remembers the answer.
  // /chat?voice=listen just joins. Either way the screen stays on.
  var launch = (new URLSearchParams(location.search).get("voice") || "").toLowerCase();
  var launched = false;
  function autoLaunch(v) {
    if (launched || !launch || state !== "off") return;
    if (launch === "talk" ? !(ADMIN || v.open) : !v.open) return;
    launched = true;
    join();
    if (launch === "talk") {
      var tries = 0, t = setInterval(function () {
        if (state === "in" && !joining) { clearInterval(t); talk(); }
        else if (state === "off" || ++tries > 50) clearInterval(t);
      }, 200);
    }
  }

  window.chatVoice = function (v) {
    if (!v) return;
    lastVoice = v;
    autoLaunch(v);
    if (lastEpoch !== null && v.epoch !== lastEpoch && state !== "off") hangup();   // admin cleared the room
    lastEpoch = v.epoch;
    if (state !== "off" && !v.me && !joining) hangup();   // the board no longer has us (timed out)
    var talking = (v.talking || []).length > 0;
    if (state !== "off") {
      var live = {};
      (v.tracks || []).forEach(function (t) { live[t.sid + "|" + t.track] = true; });
      Object.keys(seen).forEach(function (k) { if (!live[k]) drop(k); });
      // a listening side that is dead, or whose last pull the relay refused, starts over
      var dead = !!pc && (pc.connectionState === "failed" || pc.connectionState === "closed");
      var refused = !!(lastPull && !lastPull.ok && lastPull.error);
      pull(v.tracks || [], dead || refused);
      // a listener who came in on their own goes out the same way, a minute after the talking stops
      if (auto && state === "in") {
        if (talking) quietSince = null;
        else if (quietSince === null) quietSince = Date.now();
        else if (Date.now() - quietSince > (parseInt(el.getAttribute("data-quiet"), 10) || 60000)) { leave(true); return; }
      }
    } else if (v.open && talking && !optedOut) {
      join(true);   // someone is talking: listen, nothing to find or tap
      return;
    }
    draw();
  };
  draw();
})();

/* Filed events side panel: countdown + live event-provided body. Server time is authoritative. */
(function () {
  var root = document.getElementById("filed-event-hud");
  if (!root || root.getAttribute("data-ready") === "1") { return; }
  root.setAttribute("data-ready", "1");
  var slug = root.getAttribute("data-slug"), title = root.getAttribute("data-title") || "Event";
  var home = root.getAttribute("data-home") || "/events";
  var body = root.querySelector(".feh-body"), initial = body ? body.innerHTML : "";
  var endAt = Date.now() + (parseFloat(root.getAttribute("data-remaining")) || 0) * 1000, over = false;

  var css = document.createElement("style");
  css.appendChild(document.createTextNode(
    "#filed-event-hud{position:fixed;top:0;right:0;bottom:0;width:280px;z-index:9000;display:flex;flex-direction:column;" +
    "background:var(--filed-ui-surface,#181818);color:var(--filed-ui-text,#ddd);border-left:1px solid var(--filed-ui-border,#555);font-size:13px}" +
    "#filed-event-hud .feh-head{padding:10px 12px;border-bottom:1px solid var(--filed-ui-border-soft,#333);display:flex;align-items:center;gap:8px}" +
    "#filed-event-hud .feh-title{flex:1;font-weight:bold;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}" +
    "#filed-event-hud .feh-timer{font-size:22px;font-variant-numeric:tabular-nums;font-weight:bold}" +
    "#filed-event-hud .feh-timer.low{color:#ff8a8a}" +
    "#filed-event-hud .feh-toggle{background:var(--filed-ui-control,#252525);color:inherit;border:1px solid var(--filed-ui-border,#555);cursor:pointer;padding:2px 8px}" +
    "#filed-event-hud .feh-body{flex:1;overflow-y:auto;padding:8px 12px}" +
    "#filed-event-hud.collapsed{top:auto;bottom:0;height:auto;width:100%;border-left:0;border-top:1px solid var(--filed-ui-border,#555)}" +
    "#filed-event-hud.collapsed .feh-body{display:none}" +
    "body.fe-active{padding-right:300px}body.fe-active.fe-collapsed{padding-right:20px;padding-bottom:56px}" +
    "body.fe-active .file-browser-nav{display:none}" +
    "#feh-over{position:fixed;inset:0;z-index:9500;background:rgba(0,0,0,.82);display:flex;align-items:center;justify-content:center}" +
    "#feh-over div{background:var(--filed-ui-surface,#181818);border:1px solid var(--filed-ui-border,#555);padding:28px 36px;text-align:center}" +
    "#feh-over h2{margin:0 0 10px}" +
    "@media(max-width:700px){#filed-event-hud{top:auto;height:45vh;width:100%;border-left:0;border-top:1px solid var(--filed-ui-border,#555)}body.fe-active{padding-right:20px;padding-bottom:45vh}}"));
  document.head.appendChild(css);
  document.body.className += " fe-active";

  var head = document.createElement("div");
  head.className = "feh-head";
  head.innerHTML = '<span class="feh-title"></span><span class="feh-timer">0:00</span><button type="button" class="feh-toggle" title="Collapse">_</button>';
  head.querySelector(".feh-title").appendChild(document.createTextNode(title));
  root.insertBefore(head, body);
  var timer = head.querySelector(".feh-timer");
  head.querySelector(".feh-toggle").onclick = function () {
    var c = (" " + root.className + " ").indexOf(" collapsed ") >= 0;
    root.className = c ? "" : "collapsed";
    document.body.className = document.body.className.replace(/ ?fe-collapsed/, "") + (c ? "" : " fe-collapsed");
  };

  function fmt(s) { s = Math.max(0, Math.ceil(s)); var m = Math.floor(s / 60), r = s % 60; return m + ":" + (r < 10 ? "0" : "") + r; }
  function finish() {
    if (over) { return; }
    over = true;
    var o = document.createElement("div");
    o.id = "feh-over";
    o.innerHTML = '<div><h2>Time\u2019s up!</h2><p>Your run is over.</p><p><a class="button" href="' + home + '">See your score</a></p></div>';
    document.body.appendChild(o);
  }
  function tick() {
    var left = (endAt - Date.now()) / 1000;
    timer.firstChild ? (timer.firstChild.nodeValue = fmt(left)) : timer.appendChild(document.createTextNode(fmt(left)));
    timer.className = "feh-timer" + (left <= 30 ? " low" : "");
    if (left <= 0) { poll(); }
  }
  function poll() {
    if (over || !window.fetch) { return; }
    fetch("/events/_state", {credentials: "same-origin", headers: {"Accept": "application/json", "X-Requested-With": "XMLHttpRequest"}})
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d.active) { finish(); return; }
        endAt = Date.now() + d.remaining * 1000;
        if (body && d.html !== initial) { var top = body.scrollTop; body.innerHTML = d.html; initial = d.html; body.scrollTop = top; }
      })["catch"](function () {});
  }
  tick();
  setInterval(tick, 250);
  setInterval(poll, 3000);
}());

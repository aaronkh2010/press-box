// Press Box: favorite team + news filters. Works on a plain static site (localStorage only).
(function () {
  var PB = window.PB || {teams: {}}, KEY = "pressbox-fav" + (PB.save ? ":" + PB.save : "");
  // A pick made on the site is remembered along with the build's favorite at that moment, so choosing a new
  // favorite in Press Box itself (menu or `team` command) takes over again after the next build.
  function fav() {
    var raw = localStorage.getItem(KEY);
    if (raw === null) return PB.defaultFav || "";
    try { var o = JSON.parse(raw); if (o && typeof o === "object") return o.d === (PB.defaultFav || "") ? o.v : (PB.defaultFav || ""); } catch (e) {}
    return PB.defaultFav || "";  // older plain-value picks: defer to the build
  }
  function setFav(v) { localStorage.setItem(KEY, JSON.stringify({v: v, d: PB.defaultFav || ""})); apply(); }
  function teamUrl(id) { var t = PB.teams[id]; return t ? PB.root + "teams/" + t[0] + ".html" : "#"; }

  function apply() {
    var f = fav(), t = PB.teams[f];
    var sel = document.getElementById("fav-select");
    if (sel) sel.value = f;
    var link = document.getElementById("myteam-link");
    if (link) {
      link.hidden = !t;
      if (t) { link.href = teamUrl(f); link.querySelector("span").textContent = t[2]; }
    }
    // home page: favorite team's latest headlines
    var box = document.getElementById("fav-box"), data = document.getElementById("team-headlines");
    if (box && data) {
      var all = JSON.parse(data.textContent || "{}"), list = all[f] || [];
      box.hidden = !t || !list.length;
      if (t) {
        document.getElementById("fav-name").textContent = t[1];
        document.getElementById("fav-all").href = PB.root + "news/team/" + t[0] + ".html";
        document.getElementById("fav-list").innerHTML = list.map(function (a) {
          return '<li><a href="' + PB.root + 'news/' + a.s + '.html"></a></li>';
        }).join("");
        var as = document.querySelectorAll("#fav-list a");
        list.forEach(function (a, i) { as[i].textContent = a.h; });
      }
    }
    if (window.PBfilter) window.PBfilter();
  }

  document.addEventListener("DOMContentLoaded", function () {
    var sel = document.getElementById("fav-select");
    if (sel) sel.addEventListener("change", function () { setFav(sel.value); });

    // news archive: filter by team / section, sort, page
    var list = document.getElementById("archive");
    if (list) {
      var items = Array.prototype.slice.call(list.children), shown = 40;
      var fTeam = document.getElementById("f-team"), fSec = document.getElementById("f-section"),
          fSort = document.getElementById("f-sort"), more = document.getElementById("f-more"),
          count = document.getElementById("f-count");
      var q = new URLSearchParams(location.search);
      // default view: your favorite team's news (pick "All teams" for everything)
      fTeam.value = q.has("team") ? q.get("team") : (fav() ? "fav" : "");
      if (q.get("section")) fSec.value = q.get("section");
      window.PBfilter = function () {
        var team = fTeam.value === "fav" ? fav() : fTeam.value, sec = fSec.value, sort = fSort.value;
        var keep = items.filter(function (li) {
          return (!team || li.dataset.teams.indexOf("," + team + ",") >= 0) && (!sec || li.dataset.section === sec);
        });
        keep.sort(function (a, b) {
          if (sort === "top") return b.dataset.pri - a.dataset.pri || (b.dataset.date > a.dataset.date ? 1 : -1);
          var c = a.dataset.date < b.dataset.date ? -1 : a.dataset.date > b.dataset.date ? 1 : 0;
          return sort === "old" ? c : -c;
        });
        items.forEach(function (li) { li.style.display = "none"; });
        keep.forEach(function (li, i) { list.appendChild(li); if (i < shown) li.style.display = "block"; });
        count.textContent = keep.length + " article" + (keep.length === 1 ? "" : "s");
        more.hidden = keep.length <= shown;
      };
      [fTeam, fSec, fSort].forEach(function (el) { el.addEventListener("change", function () { shown = 40; window.PBfilter(); }); });
      more.addEventListener("click", function () { shown += 40; window.PBfilter(); });
    }
    apply();
  });
})();

// click a column header to sort a .sortable table
(function () {
  document.addEventListener("click", function (ev) {
    var th = ev.target.closest && ev.target.closest("table.sortable th");
    if (!th) return;
    var table = th.closest("table"), idx = Array.prototype.indexOf.call(th.parentNode.children, th);
    var body = table.tBodies[0], rows = Array.prototype.slice.call(body.rows);
    var asc = th.classList.contains("sorted") ? !th._asc : /ERA|FIP|BABIP|#/.test(th.textContent) && !/x?wOBA/.test(th.textContent);
    if (/ERA|FIP/.test(th.textContent) && !th.classList.contains("sorted")) asc = true;
    th._asc = asc;
    Array.prototype.forEach.call(th.parentNode.children, function (h) { h.classList.remove("sorted"); });
    th.classList.add("sorted");
    var val = function (r) { var t = r.cells[idx].textContent.trim(), n = parseFloat(t); return isNaN(n) ? t : n; };
    rows.sort(function (a, b) { var x = val(a), y = val(b); return (x < y ? -1 : x > y ? 1 : 0) * (asc ? 1 : -1); });
    rows.forEach(function (r) { body.appendChild(r); });
  });
})();

// switch between built saves (site/<save>/ folders side by side)
(function () {
  function init() {
    var saves = window.PB_SAVES || [], PB = window.PB || {};
    var pick = document.getElementById("save-pick"), sel = document.getElementById("save-select");
    if (!pick || !sel || saves.length < 2) return;
    saves.forEach(function (s) {
      var o = document.createElement("option");
      o.value = s.slug; o.textContent = s.name;
      if (s.slug === PB.save) o.selected = true;
      sel.appendChild(o);
    });
    pick.hidden = false;
    sel.addEventListener("change", function () {
      if (sel.value && sel.value !== PB.save) location.href = PB.root + "../" + sel.value + "/index.html";
    });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();

// The "Add save" button opens the local Press Box dashboard; it means nothing on a published copy of the site.
(function () {
  var local = location.protocol === "file:" || /^(localhost|127\.0\.0\.1|\[::1\])$/.test(location.hostname);
  if (!local) document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll(".addsave").forEach(function (a) { a.style.display = "none"; });
  });
})();

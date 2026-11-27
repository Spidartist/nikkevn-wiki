/* Static-mirror replacements for the wiki's server-side JS (TabberNeue, Slideshow,
 * collapsible tables, search suggestions, random page). No dependencies. */
(function () {
  'use strict';
  var ROOT = document.documentElement.getAttribute('data-root') || './';

  /* ---------- TabberNeue ---------- */
  function initTabber(tabber) {
    var header = tabber.querySelector(':scope > .tabber__header');
    var section = tabber.querySelector(':scope > .tabber__section');
    if (!header || !section) return;
    var tabs = Array.prototype.slice.call(header.querySelectorAll('.tabber__tab'));
    var panels = Array.prototype.slice.call(section.children).filter(function (p) {
      return p.classList.contains('tabber__panel');
    });
    function activate(i, scroll) {
      tabs.forEach(function (t, j) {
        t.setAttribute('aria-selected', j === i ? 'true' : 'false');
        t.tabIndex = j === i ? 0 : -1;
      });
      panels.forEach(function (p, j) { p.classList.toggle('is-active', j === i); });
      if (scroll && tabs[i]) tabs[i].scrollIntoView({ block: 'nearest', inline: 'nearest' });
    }
    tabs.forEach(function (t, i) {
      t.addEventListener('click', function (e) {
        e.preventDefault();
        activate(i, false);
        if (history.replaceState) history.replaceState(null, '', '#' + (panels[i] && panels[i].id || ''));
      });
    });
    var start = 0;
    if (location.hash) {
      var id = decodeURIComponent(location.hash.slice(1));
      panels.forEach(function (p, j) { if (p.id === id || p.querySelector('[id="' + id.replace(/"/g, '') + '"]')) start = j; });
    }
    activate(start, false);
    tabber.classList.remove('tabber--init');
    tabber.classList.add('tabber--live', 'tabber--static');
  }

  /* ---------- Javascript Slideshow ---------- */
  function initSlideshow(el) {
    var slides = Array.prototype.slice.call(el.children).filter(function (c) { return c.tagName === 'DIV'; });
    if (slides.length < 2) return;
    var delay = parseInt(el.getAttribute('data-refresh'), 10) || 4000;
    var fade = (el.getAttribute('data-transition') || '') === 'fade';
    var ft = parseInt(el.getAttribute('data-transitiontime'), 10) || 400;
    var seq = el.getAttribute('data-sequence') || 'forward';
    var i = 0;
    slides.forEach(function (s, j) {
      s.style.display = j === 0 ? 'block' : 'none';
      if (fade) s.style.transition = 'opacity ' + ft + 'ms';
    });
    setInterval(function () {
      var next = seq === 'random' ? Math.floor(Math.random() * slides.length)
        : seq === 'backward' ? (i - 1 + slides.length) % slides.length : (i + 1) % slides.length;
      if (next === i) return;
      slides[i].style.display = 'none';
      var s = slides[next];
      if (fade) { s.style.opacity = '0'; s.style.display = 'block'; void s.offsetWidth; s.style.opacity = '1'; }
      else s.style.display = 'block';
      i = next;
    }, delay);
  }

  /* ---------- mw-collapsible ---------- */
  function initCollapsible(el) {
    var collapsed = el.classList.contains('mw-collapsed');
    var isTable = el.tagName === 'TABLE';
    var toggle = document.createElement('span');
    toggle.className = 'mw-collapsible-toggle mw-collapsible-toggle-default';
    toggle.setAttribute('role', 'button');
    toggle.tabIndex = 0;
    var a = document.createElement('a');
    a.className = 'mw-collapsible-text';
    a.href = '#';
    toggle.appendChild(a);
    var custom = /^mw-customcollapsible-/.test(el.id || '') &&
      document.querySelectorAll('.mw-customtoggle-' + el.id.replace(/^mw-customcollapsible-/, ''));
    var useDefault = !(custom && custom.length);
    function body() {
      if (isTable) {
        var rows = Array.prototype.slice.call(el.querySelectorAll(':scope > tbody > tr, :scope > thead > tr, :scope > tr'));
        return rows.slice(1);
      }
      return Array.prototype.slice.call(el.children).filter(function (c) { return c !== toggle && !c.classList.contains('mw-collapsible-toggle'); });
    }
    function set(c) {
      collapsed = c;
      body().forEach(function (n) { n.style.display = c ? 'none' : ''; });
      a.textContent = c ? 'hiện' : 'ẩn';
      el.classList.toggle('mw-collapsed', c);
      if (!c) el.querySelectorAll('video.mirror-gif').forEach(function (v) { v.play().catch(function () {}); });
    }
    function flip(e) { if (e) e.preventDefault(); set(!collapsed); }
    toggle.addEventListener('click', flip);
    if (!useDefault) {
      toggle = null;
    } else if (isTable) {
      var firstRow = el.querySelector('tr');
      var cell = firstRow && firstRow.lastElementChild;
      if (cell) cell.insertBefore(toggle, cell.firstChild);
    } else {
      el.insertBefore(toggle, el.firstChild);
    }
    if (custom) Array.prototype.forEach.call(custom, function (t) { t.style.cursor = 'pointer'; t.addEventListener('click', flip); });
    set(collapsed);
  }

  /* ---------- Search suggestions ---------- */
  // Lowercase + strip Vietnamese diacritics, keeping string length unchanged so that
  // offsets found in the normalized text are valid in the original text.
  var normCache = {};
  function normChar(c) {
    var r = normCache[c];
    if (r === undefined) {
      r = c.normalize('NFD').charAt(0).toLowerCase();
      if (r === 'đ') r = 'd';
      if (r.length !== 1) r = c;
      normCache[c] = r;
    }
    return r;
  }
  function norm(s) {
    var out = '';
    for (var i = 0; i < s.length; i++) out += normChar(s.charAt(i));
    return out;
  }
  function initSearch() {
    var titles = window.WIKI_TITLES || [];
    document.querySelectorAll('form#searchform, form.cdx-search-input, #p-search form').forEach(function (form) {
      form.setAttribute('action', ROOT + 'search.html');
      form.setAttribute('method', 'get');
      Array.prototype.forEach.call(form.querySelectorAll('input[type=hidden]'), function (h) { h.remove(); });
      var input = form.querySelector('input[name=search]');
      if (!input || input.dataset.bound) return;
      input.dataset.bound = '1';
      var box = document.createElement('ul');
      box.className = 'mirror-suggest';
      box.hidden = true;
      input.parentNode.style.position = 'relative';
      input.parentNode.appendChild(box);
      var sel = -1, items = [];
      function render() {
        var q = norm(input.value.trim());
        box.innerHTML = '';
        sel = -1;
        if (!q) { box.hidden = true; return; }
        var hits = [];
        for (var i = 0; i < titles.length && hits.length < 12; i++) {
          if (norm(titles[i][0]).indexOf(q) === 0) hits.push(titles[i]);
        }
        for (var j = 0; j < titles.length && hits.length < 12; j++) {
          var n = norm(titles[j][0]).indexOf(q);
          if (n > 0 && hits.indexOf(titles[j]) < 0) hits.push(titles[j]);
        }
        items = hits.map(function (t) {
          var li = document.createElement('li');
          var a = document.createElement('a');
          a.href = ROOT + t[1];
          a.textContent = t[0];
          li.appendChild(a);
          box.appendChild(li);
          return a;
        });
        var li = document.createElement('li');
        li.className = 'mirror-suggest-full';
        var a = document.createElement('a');
        a.href = ROOT + 'search.html?search=' + encodeURIComponent(input.value.trim());
        a.textContent = 'Tìm kiếm toàn văn: “' + input.value.trim() + '”';
        li.appendChild(a);
        box.appendChild(li);
        items.push(a);
        box.hidden = false;
      }
      input.addEventListener('input', render);
      input.addEventListener('focus', render);
      input.addEventListener('keydown', function (e) {
        if (box.hidden) return;
        if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
          e.preventDefault();
          sel = (sel + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length;
          items.forEach(function (a, i) { a.parentNode.classList.toggle('is-sel', i === sel); });
        } else if (e.key === 'Enter' && sel >= 0) {
          e.preventDefault();
          location.href = items[sel].href;
        } else if (e.key === 'Escape') { box.hidden = true; }
      });
      document.addEventListener('click', function (e) { if (!form.contains(e.target)) box.hidden = true; });
    });
  }

  /* ---------- Full-text search page ---------- */
  function initSearchPage() {
    var out = document.getElementById('mirror-search-results');
    if (!out) return;
    var q = new URLSearchParams(location.search).get('search') || '';
    var heading = document.getElementById('mirror-search-q');
    document.querySelectorAll('input[name=search]').forEach(function (i) { i.value = q; });
    if (!q.trim()) { out.textContent = 'Nhập từ khóa vào ô tìm kiếm.'; return; }
    if (heading) heading.textContent = q;
    var titles = window.WIKI_TITLES || [];
    var nq = norm(q.trim());
    var exact = titles.filter(function (t) { return norm(t[0]) === nq; });
    if (exact.length === 1 && !/[?&]fulltext=/.test(location.search)) { location.replace(ROOT + exact[0][1]); return; }
    out.textContent = 'Đang tìm…';
    fetch(ROOT + 'assets/search-index.json').then(function (r) { return r.json(); }).then(function (idx) {
      var terms = nq.split(/\s+/).filter(Boolean);
      var res = [];
      idx.forEach(function (p) {
        var nt = norm(p.t), nx = p.n || (p.n = norm(p.x));
        var score = 0;
        for (var i = 0; i < terms.length; i++) {
          var inT = nt.indexOf(terms[i]) >= 0, inX = nx.indexOf(terms[i]) >= 0;
          if (!inT && !inX) return;
          score += (inT ? 10 : 0) + (inX ? 1 : 0) + (nt.indexOf(terms[i]) === 0 ? 15 : 0);
        }
        if (nt === nq) score += 100;
        else if (nt.indexOf(nq) >= 0) score += 30;
        res.push([score, p]);
      });
      res.sort(function (a, b) { return b[0] - a[0]; });
      out.innerHTML = '';
      var info = document.createElement('p');
      info.textContent = res.length ? 'Tìm thấy ' + res.length + ' trang.' : 'Không tìm thấy trang nào.';
      out.appendChild(info);
      var ul = document.createElement('ul');
      ul.className = 'mw-search-results';
      res.slice(0, 200).forEach(function (r) {
        var p = r[1];
        var li = document.createElement('li');
        li.className = 'mw-search-result';
        var a = document.createElement('a');
        a.href = ROOT + p.u;
        a.textContent = p.t;
        var h = document.createElement('div');
        h.className = 'mw-search-result-heading';
        h.appendChild(a);
        li.appendChild(h);
        var k = p.n.indexOf(terms[0]);
        if (k >= 0) {
          var s = Math.max(0, k - 80);
          var d = document.createElement('div');
          d.className = 'searchresult';
          d.textContent = (s ? '…' : '') + p.x.substr(s, 220) + '…';
          li.appendChild(d);
        }
        ul.appendChild(li);
      });
      out.appendChild(ul);
    }).catch(function () {
      out.textContent = 'Không tải được chỉ mục tìm kiếm (trình duyệt chặn fetch khi mở bằng file://). Hãy mở qua web.';
    });
  }

  /* ---------- Random page ---------- */
  function initRandom() {
    var titles = (window.WIKI_TITLES || []).filter(function (t) { return t[2] === 0; });
    document.querySelectorAll('a.mirror-random').forEach(function (a) {
      a.addEventListener('click', function (e) {
        if (!titles.length) return;
        e.preventDefault();
        location.href = ROOT + titles[Math.floor(Math.random() * titles.length)][1];
      });
    });
  }

  /* ---------- Vector 2022 TOC collapse toggles ---------- */
  function initToc() {
    document.querySelectorAll('.vector-toc-toggle').forEach(function (b) {
      b.addEventListener('click', function () {
        var li = b.closest('.vector-toc-list-item');
        if (li) li.classList.toggle('vector-toc-list-item-expanded');
      });
    });
  }

  /* ---------- Spoilers extension ---------- */
  function initSpoiler(el) {
    var btn = el.querySelector(':scope > .spoilers-button');
    var body = el.querySelector(':scope > .spoilers-body');
    if (!btn || !body) return;
    var show = el.getAttribute('data-showtext') || 'Spoiler';
    var hide = el.getAttribute('data-hidetext') || 'Ẩn';
    btn.textContent = show;
    btn.setAttribute('role', 'button');
    btn.tabIndex = 0;
    btn.addEventListener('click', function () {
      var open = body.style.display === 'none' || !body.style.display;
      body.style.display = open ? 'block' : 'none';
      btn.textContent = open ? hide : show;
    });
  }

  /* ---------- GIF-as-video: play only while visible ---------- */
  function initGifVideos() {
    var vids = document.querySelectorAll('video.mirror-gif');
    if (!vids.length) return;
    vids.forEach(function (v) { v.muted = true; });
    if (!('IntersectionObserver' in window)) return;
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) e.target.play().catch(function () {});
        else e.target.pause();
      });
    }, { rootMargin: '200px' });
    vids.forEach(function (v) { io.observe(v); });
  }

  function init() {
    document.querySelectorAll('.spoilers').forEach(initSpoiler);
    initGifVideos();
    document.querySelectorAll('.tabber').forEach(initTabber);
    document.querySelectorAll('div.slideshow').forEach(initSlideshow);
    document.querySelectorAll('.mw-collapsible').forEach(initCollapsible);
    initSearch();
    initSearchPage();
    initRandom();
    initToc();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();

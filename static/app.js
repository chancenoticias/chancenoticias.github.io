(function () {
  var pt = document.documentElement.lang.indexOf('pt') === 0;
  var tz = 'America/Sao_Paulo', loc = pt ? 'pt-BR' : 'en-US';

  function rel(d) {
    var m = Math.round((Date.now() - d) / 60000);
    if (m < 1) return pt ? 'agora' : 'just now';
    if (m < 60) return pt ? 'há ' + m + ' min' : m + ' min ago';
    var h = Math.round(m / 60);
    if (h < 24) return pt ? 'há ' + h + ' h' : h + ' h ago';
    return d.toLocaleDateString(loc, { timeZone: tz, day: '2-digit', month: 'short' });
  }
  document.querySelectorAll('time[data-rel]').forEach(function (t) { t.textContent = rel(new Date(t.dataset.rel)); });
  document.querySelectorAll('time[data-hm]').forEach(function (t) {
    var d = new Date(t.dataset.hm);
    var hoje = new Date().toLocaleDateString(loc, { timeZone: tz }) === d.toLocaleDateString(loc, { timeZone: tz });
    t.textContent = hoje ? d.toLocaleTimeString(loc, { timeZone: tz, hour: '2-digit', minute: '2-digit' })
                         : d.toLocaleDateString(loc, { timeZone: tz, day: '2-digit', month: '2-digit' });
  });
  document.querySelectorAll('time[data-abs]').forEach(function (t) {
    t.textContent = new Date(t.dataset.abs).toLocaleString(loc,
      { timeZone: tz, day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) + (pt ? ' (Brasília)' : ' (Brasília time)');
  });

  // abrangência (Global / Brasil): lembrada no navegador
  var nav = document.querySelector('.sections');
  function lerEsc() { try { return localStorage.getItem('crivo_escopo') || 'global'; } catch (e) { return 'global'; } }
  function gravarEsc(v) { try { localStorage.setItem('crivo_escopo', v); } catch (e) {} }
  if (nav) {
    var pagEsc = nav.dataset.escopo;  // 'global' ou 'brasil' nas capas; vazio nas internas
    if (pagEsc) gravarEsc(pagEsc);
    var esc = pagEsc || lerEsc();
    if (!pagEsc && esc === 'brasil') {  // página interna: menu e logo levam à capa do Brasil
      var g = nav.dataset.homeG, b = nav.dataset.homeB;
      document.querySelectorAll('.sections a:not([data-esc]), a.logo').forEach(function (a) {
        var h = a.getAttribute('href'); if (h.indexOf(g) === 0) a.setAttribute('href', b + h.slice(g.length));
      });
    }
    nav.querySelectorAll('[data-esc]').forEach(function (a) {
      a.classList.toggle('on', a.dataset.esc === esc);
      a.addEventListener('click', function () { gravarEsc(a.dataset.esc); });
    });
  }

  var portal = document.getElementById('portal'), lista = document.getElementById('lista');
  var grid = document.getElementById('grid'), q = document.getElementById('q');
  if (!portal) {  // páginas internas: só marca a editoria no menu
    return;
  }
  var state;
  function readHash() {
    state = { tema: '', regiao: '', formato: '', q: '' };
    location.hash.replace('#', '').split('&').forEach(function (kv) {
      var p = kv.split('='); if (p[0] in state) state[p[0]] = decodeURIComponent(p[1] || '');
    });
  }
  function writeHash() {
    var h = Object.keys(state).filter(function (k) { return state[k]; })
      .map(function (k) { return k + '=' + encodeURIComponent(state[k]); }).join('&');
    history.replaceState(null, '', h ? '#' + h : location.pathname);
  }
  // busca por início de palavra, sem acento ("fed" acha "Fed", mas não "federal"... só se a palavra começar assim)
  function semAcento(x) { return (x || '').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, ''); }
  function casa(texto, q) {
    var t = ' ' + semAcento(texto).replace(/[^a-z0-9]+/g, ' ') + ' ';
    return semAcento(q).split(/[^a-z0-9]+/).filter(Boolean).every(function (p) { return t.indexOf(' ' + p + (p.length <= 3 ? ' ' : '')) !== -1; });
  }
  function apply() {
    var filtrando = !!(state.tema || state.formato || state.q || state.regiao);
    portal.hidden = filtrando; lista.hidden = !filtrando;
    var shown = 0;
    grid.querySelectorAll('.card').forEach(function (c) {
      var ok = (!state.tema || c.dataset.tema === state.tema) &&
               (!state.regiao || c.dataset.regiao === state.regiao) &&
               (!state.formato || c.dataset.formato.split(' ').indexOf(state.formato) !== -1) &&
               (!state.q || casa(c.dataset.texto, state.q));
      c.hidden = !ok; if (ok) shown++;
    });
    document.getElementById('nada').hidden = !filtrando || shown > 0;
    document.querySelectorAll('.chips').forEach(function (g) {
      g.querySelectorAll('.chip').forEach(function (b) { b.classList.toggle('on', b.dataset.v === state[g.dataset.group]); });
    });
    var sec = state.formato === 'checagem' ? 'checagem' : state.tema;
    document.querySelectorAll('.sections a[data-sec]').forEach(function (a) { a.classList.toggle('on', a.dataset.sec === sec); });
    document.querySelectorAll('[data-so-tema]').forEach(function (el) { el.hidden = el.dataset.soTema !== state.tema || !!state.q; });
    if (q.value !== state.q) q.value = state.q;
  }
  document.querySelectorAll('.chips').forEach(function (g) {
    g.addEventListener('click', function (e) {
      var b = e.target.closest('.chip'); if (!b) return;
      state[g.dataset.group] = b.dataset.v; writeHash(); apply();
    });
  });
  q.addEventListener('input', function () { state.q = q.value.trim(); writeHash(); apply(); });
  // Enter: busca em todas as matérias (página de busca)
  q.addEventListener('keydown', function (e) { if (e.key === 'Enter' && q.value.trim()) { location.href = q.dataset.busca + '?q=' + encodeURIComponent(q.value.trim()); } });
  window.addEventListener('hashchange', function () { readHash(); apply(); window.scrollTo(0, 0); });
  readHash(); apply();
})();

(function () {
  var pt = document.documentElement.lang.indexOf('pt') === 0;
  var tz = 'America/Sao_Paulo';

  // horários: relativo nos cards, absoluto (Brasília) nas matérias
  function rel(d) {
    var m = Math.round((Date.now() - d) / 60000);
    if (m < 1) return pt ? 'agora' : 'just now';
    if (m < 60) return pt ? 'há ' + m + ' min' : m + ' min ago';
    var h = Math.round(m / 60);
    if (h < 24) return pt ? 'há ' + h + ' h' : h + ' h ago';
    return d.toLocaleDateString(pt ? 'pt-BR' : 'en-US', { timeZone: tz, day: '2-digit', month: 'short' });
  }
  document.querySelectorAll('time[data-rel]').forEach(function (t) { t.textContent = rel(new Date(t.dataset.rel)); });
  document.querySelectorAll('time[data-abs]').forEach(function (t) {
    t.textContent = new Date(t.dataset.abs).toLocaleString(pt ? 'pt-BR' : 'en-US',
      { timeZone: tz, day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) + (pt ? ' (Brasília)' : ' (Brasília time)');
  });

  // filtros da página inicial
  var grid = document.getElementById('grid');
  if (!grid) return;
  var state = { tema: '', regiao: '', formato: '', q: '' };
  try {
    location.hash.replace('#', '').split('&').forEach(function (kv) {
      var p = kv.split('='); if (p[0] in state) state[p[0]] = decodeURIComponent(p[1] || '');
    });
  } catch (e) {}
  var q = document.getElementById('q');
  q.value = state.q;

  function apply() {
    var shown = 0;
    grid.querySelectorAll('.card').forEach(function (c) {
      var ok = (!state.tema || c.dataset.tema === state.tema) &&
               (!state.regiao || c.dataset.regiao === state.regiao) &&
               (!state.formato || c.dataset.formato.split(' ').indexOf(state.formato) !== -1) &&
               (!state.q || c.dataset.texto.indexOf(state.q.toLowerCase()) !== -1);
      c.hidden = !ok; if (ok) shown++;
    });
    document.getElementById('nada').hidden = shown > 0;
    document.querySelectorAll('.chips').forEach(function (g) {
      g.querySelectorAll('.chip').forEach(function (b) { b.classList.toggle('on', b.dataset.v === state[g.dataset.group]); });
    });
    var h = Object.keys(state).filter(function (k) { return state[k]; })
      .map(function (k) { return k + '=' + encodeURIComponent(state[k]); }).join('&');
    history.replaceState(null, '', h ? '#' + h : location.pathname);
  }
  document.querySelectorAll('.chips').forEach(function (g) {
    g.addEventListener('click', function (e) {
      var b = e.target.closest('.chip'); if (!b) return;
      state[g.dataset.group] = b.dataset.v; apply();
    });
  });
  q.addEventListener('input', function () { state.q = q.value.trim(); apply(); });
  apply();
})();

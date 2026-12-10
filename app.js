/* Risk Lab - 体系知識と最新動向のインプット用PWA */
'use strict';

const STORE_KEY = 'risklab.progress.v1';
const state = { units: [], domains: [], news: [], newsUpdated: null, tab: 'news', newsFilter: 'all', history: [] };

/* ---------- 進捗の保存（ブラウザ内のみ） ---------- */
function loadProgress() {
  try { return JSON.parse(localStorage.getItem(STORE_KEY)) || { read: {}, quiz: {} }; }
  catch (e) { return { read: {}, quiz: {} }; }
}
function saveProgress(p) {
  try { localStorage.setItem(STORE_KEY, JSON.stringify(p)); } catch (e) { /* 保存できない環境では無視 */ }
}
let progress = loadProgress();

function unitStatus(id) {
  const u = state.units.find(x => x.id === id);
  if (!u) return 'none';
  const q = progress.quiz[id] || {};
  const allCorrect = u.quiz.length > 0 && u.quiz.every((_, i) => q[i] === true);
  if (allCorrect) return 'done';
  if (progress.read[id]) return 'read';
  return 'none';
}

/* ---------- ユーティリティ ---------- */
const $view = document.getElementById('view');
const $title = document.getElementById('pageTitle');
const $back = document.getElementById('backBtn');

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function domainOf(id) { return state.domains.find(d => d.id === id); }
function unitById(id) { return state.units.find(u => u.id === id); }
function fmtDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (isNaN(d)) return esc(iso);
  return `${d.getFullYear()}/${d.getMonth() + 1}/${d.getDate()}`;
}
function tagHtml(tag) {
  const u = unitById(tag);
  if (u) return `<button class="tag ${u.domain}" data-unit="${u.id}">${esc(u.title)}</button>`;
  const d = domainOf(tag);
  if (d) return `<button class="tag ${d.id}" data-domain="${d.id}">${esc(d.name)}</button>`;
  return '';
}
const KIND_LABEL = { policy: '制度・政策', threat: '脅威動向', vulnerability: '脆弱性', other: '' };
function guessKind(title) {
  return /脆弱性|セキュリティ更新|Weekly Report|アップデート/.test(title || '') ? 'vulnerability' : 'other';
}
function safeUrl(u) { return /^https?:\/\//.test(u || '') ? u : ''; }

/* ---------- データの読み込み ---------- */
async function loadData() {
  const [units, news] = await Promise.all([
    fetch('data/units.json', { cache: 'no-cache' }).then(r => r.json()),
    fetch('data/news.json', { cache: 'no-cache' }).then(r => r.json()).catch(() => ({ items: [] }))
  ]);
  state.units = units.units;
  state.domains = units.domains;
  state.unitsAsOf = units.asOf;
  state.news = (news.items || []).sort((a, b) => (b.published || '').localeCompare(a.published || ''));
  state.newsUpdated = news.updated || null;
}

/* ---------- 画面：今日の動向 ---------- */
function renderNews() {
  $title.textContent = '今日の動向';
  const filters = [{ id: 'all', name: 'すべて' }, ...state.domains];
  let items = state.news;
  if (state.newsFilter !== 'all') {
    items = items.filter(n => (n.tags || []).some(t => t === state.newsFilter || (unitById(t) || {}).domain === state.newsFilter));
  }
  const isVuln = n => (n.kind || guessKind(n.title)) === 'vulnerability';
  const main = items.filter(n => !isVuln(n)).slice(0, 60);
  const vulns = items.filter(isVuln).slice(0, 60);
  const card = n => `
    <article class="card news-item">
      <div class="muted">${KIND_LABEL[n.kind || guessKind(n.title)] ? `<span class="kind ${esc(n.kind || guessKind(n.title))}">${KIND_LABEL[n.kind || guessKind(n.title)]}</span>` : ''}${esc(n.source)}・${fmtDate(n.published)}</div>
      <h3><a href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">${esc(n.title_ja || n.title)}</a></h3>
      ${n.title_ja ? `<div class="muted">${esc(n.title)}</div>` : ''}
      ${(n.summary || []).length ? `<ul>${n.summary.map(s => `<li>${esc(s)}</li>`).join('')}</ul>` : ''}
      ${n.insight ? `<div class="insight"><b>コンサルとしての論点：</b>${esc(n.insight)}</div>` : ''}
      <div style="margin-top:8px">${(n.tags || []).map(tagHtml).join('')}</div>
    </article>`;
  const vulnRow = n => `
    <li><a href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">${esc(n.title_ja || n.title)}</a>
      <span class="muted">${esc(n.source)}・${fmtDate(n.published)}</span>
      ${(n.summary || [])[0] ? `<div class="muted">${esc(n.summary[0])}</div>` : ''}</li>`;
  const list = (main.map(card).join('') || '<div class="empty">制度・政策・脅威動向の発表はまだありません。</div>')
    + (vulns.length ? `
    <details class="card vuln-box">
      <summary><b>製品の脆弱性・更新情報</b> <span class="muted">${vulns.length}件</span></summary>
      <ul>${vulns.map(vulnRow).join('')}</ul>
    </details>` : '');
  const hasAny = items.length > 0;

  $view.innerHTML = `
    <div class="chips">${filters.map(f => `<button class="chip ${state.newsFilter === f.id ? 'on' : ''}" data-filter="${f.id}">${esc(f.name)}</button>`).join('')}</div>
    <div class="muted" style="margin:0 4px 10px">最終更新：${state.newsUpdated ? fmtDate(state.newsUpdated) : 'まだ取得していません'}（公的機関の発表をAIで要約。正確な内容は必ずリンク先で確認）</div>
    ${hasAny ? list : '<div class="empty">該当する動向はまだありません。<br>GitHub Actionsの初回実行後に表示されます。</div>'}`;
}

/* ---------- 画面：知識マップ ---------- */
function renderMap() {
  $title.textContent = '知識マップ';
  const html = state.domains.map(d => {
    const units = state.units.filter(u => u.domain === d.id);
    const done = units.filter(u => unitStatus(u.id) === 'done').length;
    const rows = ['基礎', '応用'].map(level => {
      const us = units.filter(u => u.level === level);
      if (!us.length) return '';
      return `<div class="section-title">${level}</div>` + us.map(u => {
        const st = unitStatus(u.id);
        const mark = st === 'done' ? '✓' : st === 'read' ? '●' : '○';
        return `<div class="unit-row" data-unit="${u.id}"><span class="st ${st}">${mark}</span><span class="t">${esc(u.title)}</span><span class="muted">›</span></div>`;
      }).join('');
    }).join('');
    return `
      <section id="d-${d.id}">
        <div class="domain-head"><h2 style="color:var(--${d.id})">${esc(d.name)}</h2><span class="muted">${done}/${units.length} 習得</span></div>
        <div class="muted" style="margin:0 4px 6px">${esc(d.desc)}</div>
        ${rows}
      </section>`;
  }).join('');
  $view.innerHTML = `<div class="muted" style="margin:0 4px">● 読了　✓ 確認問題すべて正解　（内容は ${esc(state.unitsAsOf)} 時点）</div>${html}`;
}

/* ---------- 画面：単元の詳細 ---------- */
function renderUnit(id) {
  const u = unitById(id);
  if (!u) return go('map');
  const d = domainOf(u.domain);
  $title.textContent = d.name;
  progress.read[id] = progress.read[id] || new Date().toISOString();
  saveProgress(progress);

  const related = state.news.filter(n => (n.tags || []).includes(id)).slice(0, 5);
  const list = arr => `<ul>${arr.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`;
  const q = progress.quiz[id] || {};

  $view.innerHTML = `
    <article class="unit">
      <span class="badge ${esc(u.level)}">${esc(u.level)}</span> <span class="muted">${esc(d.name)}</span>
      <h2>${esc(u.title)}</h2>
      <div class="card summary">${list(u.summary)}</div>
      <h3>基礎知識</h3><div class="card">${list(u.basics)}</div>
      <h3>応用・実務の論点</h3><div class="card">${list(u.applied)}</div>
      <h3>確認問題</h3>
      ${u.quiz.map((qq, i) => `
        <div class="card quiz" data-qi="${i}">
          <div class="q">Q${i + 1}. ${esc(qq.q)}</div>
          ${qq.choices.map((c, ci) => `<button class="opt" data-ci="${ci}">${esc(c)}</button>`).join('')}
          <div class="explain" hidden></div>
          ${q[i] === true ? '<div class="muted">前回：正解</div>' : q[i] === false ? '<div class="muted">前回：不正解</div>' : ''}
        </div>`).join('')}
      ${related.length ? `<h3>関連する最新動向</h3><div class="card related-news"><ul>${related.map(n => `<li><a href="${esc(safeUrl(n.url))}" target="_blank" rel="noopener">${esc(n.title)}</a> <span class="muted">${fmtDate(n.published)}</span></li>`).join('')}</ul></div>` : ''}
      <h3>一次資料</h3>
      <div class="card sources"><ul>${u.sources.map(s => `<li>${safeUrl(s.url) ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(s.title)}</a>` : esc(s.title)}</li>`).join('')}</ul></div>
    </article>`;

  $view.querySelectorAll('.quiz').forEach(box => {
    const qi = Number(box.dataset.qi);
    const qq = u.quiz[qi];
    box.querySelectorAll('.opt').forEach(btn => btn.addEventListener('click', () => {
      const ci = Number(btn.dataset.ci);
      const ok = ci === qq.answer;
      box.querySelectorAll('.opt').forEach((b, bi) => {
        b.disabled = true;
        if (bi === qq.answer) b.classList.add('correct');
        else if (bi === ci) b.classList.add('wrong');
      });
      const ex = box.querySelector('.explain');
      ex.hidden = false;
      ex.innerHTML = `<b style="color:var(${ok ? '--ok' : '--ng'})">${ok ? '正解' : '不正解'}</b>　${esc(qq.explain)}`;
      progress.quiz[id] = progress.quiz[id] || {};
      progress.quiz[id][qi] = ok;
      saveProgress(progress);
    }));
  });
}

/* ---------- 画面：進捗 ---------- */
function renderProgress() {
  $title.textContent = '進捗';
  const total = state.units.length;
  const read = state.units.filter(u => unitStatus(u.id) !== 'none').length;
  const done = state.units.filter(u => unitStatus(u.id) === 'done').length;
  const wrong = state.units.filter(u => Object.values(progress.quiz[u.id] || {}).some(v => v === false) && unitStatus(u.id) !== 'done');

  const bars = state.domains.map(d => {
    const us = state.units.filter(u => u.domain === d.id);
    const r = us.filter(u => unitStatus(u.id) !== 'none').length;
    const c = us.filter(u => unitStatus(u.id) === 'done').length;
    const pct = us.length ? Math.round(c / us.length * 100) : 0;
    return `<div class="card"><b>${esc(d.name)}</b> <span class="muted">読了 ${r}/${us.length}・習得 ${c}/${us.length}</span>
      <div class="progress-bar"><div style="width:${pct}%;background:var(--${d.id})"></div></div></div>`;
  }).join('');

  $view.innerHTML = `
    <div class="grid">
      <div class="card stat"><div class="n">${read}<span class="muted">/${total}</span></div><div class="muted">読了した単元</div></div>
      <div class="card stat"><div class="n">${done}<span class="muted">/${total}</span></div><div class="muted">習得した単元</div></div>
    </div>
    <div class="section-title">領域別</div>${bars}
    <div class="section-title">復習が必要な単元（不正解あり）</div>
    ${wrong.length ? wrong.map(u => `<div class="unit-row" data-unit="${u.id}"><span class="st read">!</span><span class="t">${esc(u.title)}</span><span class="muted">›</span></div>`).join('') : '<div class="empty">ありません</div>'}
    <div style="margin-top:20px;text-align:center"><button class="btn ghost" id="resetBtn">進捗をリセット</button></div>
    <p class="muted" style="margin-top:14px">進捗はこの端末のブラウザ内にだけ保存されます。</p>`;
  document.getElementById('resetBtn').addEventListener('click', () => {
    if (confirm('進捗をすべて消去しますか？')) { progress = { read: {}, quiz: {} }; saveProgress(progress); renderProgress(); }
  });
}

/* ---------- 画面遷移 ---------- */
function go(tab, opts = {}) {
  if (!opts.fromBack) state.history.push({ tab: state.tab, unit: state.unit });
  state.tab = tab;
  state.unit = opts.unit || null;
  document.querySelectorAll('#tabbar button').forEach(b => b.classList.toggle('active', b.dataset.tab === (tab === 'unit' ? 'map' : tab)));
  $back.hidden = tab !== 'unit';
  if (tab === 'news') renderNews();
  else if (tab === 'map') renderMap();
  else if (tab === 'progress') renderProgress();
  else if (tab === 'unit') renderUnit(opts.unit);
  window.scrollTo(0, 0);
}

document.getElementById('tabbar').addEventListener('click', e => {
  const b = e.target.closest('button[data-tab]');
  if (b) { state.history = []; go(b.dataset.tab); }
});
$back.addEventListener('click', () => {
  const prev = state.history.pop() || { tab: 'map' };
  go(prev.tab, { unit: prev.unit, fromBack: true });
});
$view.addEventListener('click', e => {
  const f = e.target.closest('[data-filter]');
  if (f) { state.newsFilter = f.dataset.filter; renderNews(); return; }
  const u = e.target.closest('[data-unit]');
  if (u) { go('unit', { unit: u.dataset.unit }); return; }
  const d = e.target.closest('[data-domain]');
  if (d) { state.newsFilter = d.dataset.domain; renderNews(); }
});

/* ---------- 起動 ---------- */
(async () => {
  try {
    await loadData();
    go('news', { fromBack: true });
  } catch (e) {
    $view.innerHTML = `<div class="empty">データを読み込めませんでした。<br>${esc(e.message)}</div>`;
  }
  if ('serviceWorker' in navigator) {
    navigator.serviceWorker.register('sw.js').catch(() => {});
  }
})();

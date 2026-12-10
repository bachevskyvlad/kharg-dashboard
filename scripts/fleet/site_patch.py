"""Insert (or replace) the "Tankers leaving Iran" section in site/product/dashboard.html and zh-dashboard.html. Idempotent: the block
between <!-- FLEET:START --> / <!-- FLEET:END --> and the script between // FLEET-JS:START / // FLEET-JS:END are rewritten each run.
  python scripts/fleet/site_patch.py"""
import os, re
HERE = os.path.dirname(os.path.abspath(__file__)); PROD = os.path.join(HERE, '..', '..', 'site', 'product')

T = {
 'en': dict(
  nav='Leaving Iran', title='Tankers leaving Iran',
  desc='Tankers 220 m and longer in Iranian waters, by size class: minus is the number that left Iranian waters, plus the number that came in. '
       'Ships moving from one Iranian port or anchorage to another stay inside and do not change the figures.',
  tilesHead='Last 4 weeks', prev='previous 4 weeks: ', chart='Tankers leaving (−) and entering (+) Iranian waters', chartW='By week, by size class.', chartM='By month, by size class.',
  week='Week', month='Month', tbl='Week by week', tblDesc='Change in tankers in Iranian waters each week (Monday to Sunday), newest first.',
  thWeek='Week of', thTotal='Total', soFar='so far', pay='Week-by-week figures — paid plan only',
  paySub='Every week by size class is available on the full plan.', req='Request full access →',
  note='Iranian waters: the sea within 15–22 km of the Iranian coast and islands, from the Iraqi border to the Pakistani border, '
       '42,300 km²; the waters around Abu Musa and Farur, crossed by international traffic, are left out. Every tanker 220 m and longer in it is counted on each Sentinel-1 radar image; each stretch of coast is imaged every 2–6 days, '
       'and the whole coast is the sum of the latest images of each stretch. The change of that sum by size class is the number of tankers '
       'that left (−) or came in (+). Length is rounded up to the next 10 m: VLCC 300 m and longer, Suezmax 260–290 m, Aframax 240–250 m, Panamax 220–230 m.',
  from_='Series from ', upd='Updated ', locale='en-GB', weekOf='Week of ',
 ),
 'zh': dict(
  nav='驶离伊朗', title='驶离伊朗的油轮',
  desc='伊朗水域内220米及以上油轮按船型分列的变化：负数为驶离伊朗水域的数量，正数为驶入的数量。在伊朗港口或锚地之间移动的船只仍在水域内，不影响数字。',
  tilesHead='最近4周', prev='前4周：', chart='驶离（−）与驶入（+）伊朗水域的油轮', chartW='按周、按船型分列。', chartM='按月、按船型分列。',
  week='周', month='月', tbl='逐周数据', tblDesc='每周（周一至周日）伊朗水域油轮数量的变化，最新在前。',
  thWeek='当周', thTotal='总计', soFar='截至目前', pay='逐周数据 — 仅限付费版',
  paySub='完整版提供按船型分列的每周数据。', req='申请完整访问 →',
  note='伊朗水域：伊朗海岸及岛屿15–22公里以内的海域，自伊拉克边界至巴基斯坦边界，面积42,300平方公里，不含国际航运经过的阿布穆萨岛和法鲁尔岛周边海域。每张Sentinel-1雷达图像上统计其中所有220米及以上油轮；'
       '每段海岸每2–6天成像一次，整个海岸为各段最新图像之和。该总和按船型的变化即驶离（−）或驶入（+）的油轮数量。'
       '船长向上取整到10米：VLCC 300米及以上，Suezmax 260–290米，Aframax 240–250米，Panamax 220–230米。',
  from_='数据始于 ', upd='更新于 ', locale='zh-CN', weekOf='当周：',
 ),
}


def section(t):
    tile = lambda k, lab: f'''
                <div>
                    <div style="font-size:0.72rem;color:var(--muted);margin-bottom:0.25rem">{lab}</div>
                    <div style="font-size:2rem;font-weight:700;color:var(--text);font-family:Archivo,sans-serif" id="fl-{k}">—</div>
                    <div style="font-size:0.7rem;color:var(--muted)" id="fl-{k}-sub">—</div>
                </div>'''
    return f'''<!-- FLEET:START -->
    <div class="section" id="sec-fleet">
        <div class="sec-title">{t['title']}</div>
        <p class="sec-desc">{t['desc']}</p>
        <div style="border-top:1.5px solid #000;padding:1.25rem 0 1rem;margin-bottom:1.25rem;">
            <div style="font-size:0.72rem;color:var(--muted);margin-bottom:0.75rem" id="fl-tiles-head">{t['tilesHead']}</div>
            <div style="display:flex;gap:2rem;flex-wrap:wrap;">{tile('vlcc', 'VLCC')}{tile('suez', 'Suezmax')}{tile('afra', 'Aframax')}{tile('pmax', 'Panamax')}
            </div>
        </div>
        <div style="border-top:1.5px solid #000;padding:1.25rem 0 1rem;margin-bottom:1.25rem;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem;flex-wrap:wrap;gap:0.5rem;">
                <div><div class="chart-ttl">{t['chart']}</div><p class="chart-desc" id="fl-chart-desc">{t['chartW']}</p></div>
                <div style="display:flex;gap:4px;flex-wrap:wrap">
                    <span style="display:flex;gap:4px" id="fl-step-btns"><button class="aq-rbtn aq-rbtn-active" data-s="w">{t['week']}</button><button class="aq-rbtn" data-s="m">{t['month']}</button></span>
                    <span style="display:flex;gap:4px;margin-left:8px" id="fl-range-btns"><button class="aq-rbtn" data-r="3m">3M</button><button class="aq-rbtn" data-r="6m">6M</button>
                    <button class="aq-rbtn aq-rbtn-active" data-r="1y">1Y</button><button class="aq-rbtn" data-r="all">ALL</button></span>
                </div>
            </div>
            <div style="position:relative;height:300px"><canvas id="flChart"></canvas></div>
            <div style="font-size:0.72rem;color:var(--dim);margin-top:0.75rem;line-height:1.6" id="fl-note">{t['note']}</div>
        </div>
        <div style="position:relative;" id="fl-table-wrap">
            <div style="border-top:1.5px solid #000;padding:1.25rem 0 1rem;">
                <div style="margin-bottom:1rem"><div class="chart-ttl">{t['tbl']}</div><p class="chart-desc">{t['tblDesc']}</p></div>
                <div style="overflow-x:auto;"><table id="fl-table" style="width:100%;border-collapse:collapse;font-size:0.75rem;font-family:Archivo,sans-serif;"><thead></thead><tbody></tbody></table></div>
            </div>
            <div id="fl-paywall" style="display:none;position:absolute;inset:0;backdrop-filter:blur(6px);background:rgba(255,255,255,0.7);align-items:center;justify-content:center;flex-direction:column;gap:0.75rem;">
                <div style="font-size:1.1rem">🔒</div>
                <div style="font-size:0.85rem;font-weight:600;color:var(--text)">{t['pay']}</div>
                <div style="font-size:0.72rem;color:var(--muted);text-align:center;max-width:280px">{t['paySub']}</div>
                <a href="https://calendly.com/bachevsky/intro" target="_blank" style="background:var(--accent);color:#fff;padding:0.5rem 1.25rem;font-size:0.75rem;text-decoration:none;margin-top:0.25rem">{t['req']}</a>
            </div>
        </div>
    </div>
    <!-- FLEET:END -->
'''


JS = r'''// FLEET-JS:START
// Tankers leaving Iran: /data/fleet.json -> exits.weekly / exits.monthly = [period, vlcc, suez, afra, pmax], change of the tankers in
// Iranian waters (minus = left, plus = came in), scripts/coast/coast.py.
const FL_T = __T__;
const FL_CLS = ['vlcc','suez','afra','pmax'], FL_LAB = {vlcc:'VLCC', suez:'Suezmax', afra:'Aframax', pmax:'Panamax'};
const FL_COL = { vlcc:'#000000', suez:'#4d4d4d', afra:'#8c8c8c', pmax:'#c9c9c9' };
let _flD = null, _flStep = 'w', _flRange = '1y', _flChart = null, _flInited = false;
function flDate(s, y) { try { return new Date(s + 'T00:00:00Z').toLocaleDateString(FL_T.locale, Object.assign({day:'numeric', month:'short', timeZone:'UTC'}, y === false ? {} : {year:'numeric'})); } catch (e) { return s; } }
function flMonth(s) { try { return new Date(s + '-01T00:00:00Z').toLocaleDateString(FL_T.locale, {month:'short', year:'numeric', timeZone:'UTC'}); } catch (e) { return s; } }
function flSet(id, v) { const e = document.getElementById(id); if (e) e.textContent = v; }
function flSg(v) { return v > 0 ? '+' + v : v < 0 ? '−' + Math.abs(v) : '0'; }
function flRows(step) { return ((_flD.exits || {})[step === 'm' ? 'monthly' : 'weekly'] || []).map(r => ({p:r[0], vlcc:r[1], suez:r[2], afra:r[3], pmax:r[4], total:r[1]+r[2]+r[3]+r[4]})); }
function flWeeksFilled() {   // every week from the first to the current one, zeros where nothing left
  const m = new Map(flRows('w').map(r => [r.p, r])); const out = []; if (!m.size) return out;
  const d = new Date([...m.keys()].sort()[0] + 'T00:00:00Z'), end = new Date(); end.setUTCDate(end.getUTCDate() - ((end.getUTCDay() + 6) % 7));
  for (; d <= end; d.setUTCDate(d.getUTCDate() + 7)) { const k = d.toISOString().slice(0,10); out.push(m.get(k) || {p:k, vlcc:0, suez:0, afra:0, pmax:0, total:0}); }
  return out;
}
function flDraw() {
  const cv = document.getElementById('flChart'); if (!cv || !_flD || typeof Chart === 'undefined') return;
  let rows = _flStep === 'm' ? flRows('m') : flWeeksFilled();
  if (_flRange !== 'all' && rows.length) { const n = {'3m':3,'6m':6,'1y':12}[_flRange]; rows = _flStep === 'm' ? rows.slice(-n) : rows.slice(-Math.round(n * 4.35)); }
  flSet('fl-chart-desc', _flStep === 'm' ? FL_T.chartM : FL_T.chartW);
  if (_flChart) { _flChart.destroy(); _flChart = null; }
  const lab = p => _flStep === 'm' ? flMonth(p) : flDate(p, rows.length > 30);
  _flChart = new Chart(cv.getContext('2d'), { type:'bar',
    data: { labels: rows.map(r => r.p), datasets: FL_CLS.map(k => ({ label: FL_LAB[k], data: rows.map(r => r[k]), backgroundColor: FL_COL[k], stack:'f', barPercentage:0.92, categoryPercentage:0.92 })) },
    options: { responsive:true, maintainAspectRatio:false, animation:false, interaction:{mode:'index', intersect:false},
      scales: { x:{ stacked:true, ticks:{ maxRotation:0, autoSkip:true, maxTicksLimit:8, callback: function (v) { return lab(this.getLabelForValue(v)); } } }, y:{ stacked:true, ticks:{precision:0}, grid:{ color: c => c.tick.value === 0 ? '#000' : 'rgba(0,0,0,0.08)' } } },
      plugins: { legend:{position:'top', align:'start'}, tooltip:{ callbacks:{ title: it => it.length ? (_flStep === 'm' ? flMonth(rows[it[0].dataIndex].p) : FL_T.weekOf + flDate(rows[it[0].dataIndex].p)) : '',
        label: c => ' ' + c.dataset.label + ': ' + flSg(c.raw), footer: it => it.length ? 'Σ ' + flSg(rows[it[0].dataIndex].total) : '' } } } } });
}
function flTiles() {
  const w = flWeeksFilled(); if (!w.length) return;
  const cur = w.slice(-4), prv = w.slice(-8, -4), sum = (a, k) => a.reduce((s, r) => s + r[k], 0);
  flSet('fl-tiles-head', FL_T.tilesHead + ' · ' + flDate(cur[0].p, false) + ' – ' + flDate(new Date().toISOString().slice(0,10)));
  FL_CLS.forEach(k => { flSet('fl-' + k, flSg(sum(cur, k))); flSet('fl-' + k + '-sub', FL_T.prev + flSg(sum(prv, k))); });
}
function flTable() {
  const tb = document.getElementById('fl-table'); if (!tb) return;
  const rows = flWeeksFilled().reverse().slice(0, 104), now = rows.length ? rows[0].p : '';
  const th = 'padding:0.4rem 0.6rem;font-weight:500', td = 'padding:0.35rem 0.6rem;text-align:right';
  tb.querySelector('thead').innerHTML = `<tr style="color:var(--dim);text-align:right;border-bottom:1px solid var(--border);"><th style="text-align:left;${th}">${FL_T.thWeek}</th>` +
    FL_CLS.map(k => `<th style="${th}">${FL_LAB[k]}</th>`).join('') + `<th style="${th}">${FL_T.thTotal}</th></tr>`;
  tb.querySelector('tbody').innerHTML = rows.map(r => `<tr style="border-bottom:1px solid rgba(0,0,0,0.064);"><td style="padding:0.35rem 0.6rem;color:var(--muted);white-space:nowrap">${flDate(r.p)}${r.p === now ? ' · ' + FL_T.soFar : ''}</td>` +
    FL_CLS.map(k => `<td style="${td}">${flSg(r[k])}</td>`).join('') + `<td style="${td};font-weight:600">${flSg(r.total)}</td></tr>`).join('');
}
function flRender() { flTiles(); flTable(); flDraw(); }
async function initFleet() {
  if (_flInited) { flDraw(); return; }
  try { _flD = await fetch('/data/fleet.json?v=' + Date.now()).then(r => { if (!r.ok) throw new Error('fleet.json ' + r.status); return r.json(); }); } catch (e) { return; }
  if (!_flD || !_flD.exits || !_flD.exits.weekly || !_flD.exits.weekly.length) return;
  _flInited = true;
  const sb = document.getElementById('fl-step-btns'), rb = document.getElementById('fl-range-btns');
  sb.addEventListener('click', e => { const b = e.target.closest('[data-s]'); if (!b) return; sb.querySelectorAll('.aq-rbtn').forEach(x => x.classList.toggle('aq-rbtn-active', x === b)); _flStep = b.dataset.s; flDraw(); });
  rb.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (!b) return; rb.querySelectorAll('.aq-rbtn').forEach(x => x.classList.toggle('aq-rbtn-active', x === b)); _flRange = b.dataset.r; flDraw(); });
  const first = _flD.exits.weekly[0][0];
  flSet('fl-note', FL_T.note + ' ' + FL_T.from_ + flDate(first) + '.' + (_flD.generated ? ' ' + FL_T.upd + flDate(_flD.generated.slice(0,10)) + '.' : ''));
  flRender();
  if (typeof _userTier !== 'undefined' && _userTier === 'trial') { const pw = document.getElementById('fl-paywall'); if (pw) pw.style.display = 'flex'; }
}
// FLEET-JS:END
'''


def script(t):
    import json
    return JS.replace('__T__', json.dumps(t, ensure_ascii=False))


def patch(fn, lang):
    p = os.path.join(PROD, fn); s = open(p, encoding='utf-8').read(); t = T[lang]
    s = re.sub(r'<!-- FLEET:START -->.*?<!-- FLEET:END -->\n', '', s, flags=re.S)
    s = re.sub(r'// FLEET-JS:START.*?// FLEET-JS:END\n', '', s, flags=re.S)
    s = re.sub(r'\n[ \t]*<div class="nav-item"[^>]*data-fleet="1"[^>]*>.*?</div>', '', s, flags=re.S)
    s = s.replace("if (id === 'fleet') { initFleet(); }\n    ", '')
    # nav: right after the Tanker queue item
    if lang == 'en':
        anchor = '''<div class="nav-item" data-sec="anchorage" onclick="showSection('anchorage')">Tanker queue</div>'''
        nav = f'''\n        <div class="nav-item" data-sec="fleet" data-fleet="1" onclick="showSection('fleet')">{t['nav']}</div>'''
    else:
        anchor = '''<div class="nav-item" onclick="showSection('anchorage')">
            <span class="nav-icon">⚓</span> 油轮队列
        </div>'''
        nav = f'''\n        <div class="nav-item" data-fleet="1" onclick="showSection('fleet')">
            <span class="nav-icon">≋</span> {t['nav']}
        </div>'''
    assert anchor in s, fn + ': nav anchor'
    s = s.replace(anchor, anchor + nav, 1)
    a2 = '<div class="section" id="sec-sts">'; assert a2 in s
    s = s.replace(a2, section(t) + '    ' + a2, 1)
    a3 = "if (id === 'sts') { initSts(); }"; assert a3 in s
    s = s.replace(a3, "if (id === 'fleet') { initFleet(); }\n    " + a3, 1)
    a4 = 'async function initSts() {'; assert a4 in s
    s = s.replace(a4, script(t) + a4, 1)
    open(p, 'w', encoding='utf-8').write(s); print('patched', fn)


if __name__ == '__main__':
    patch('dashboard.html', 'en'); patch('zh-dashboard.html', 'zh')

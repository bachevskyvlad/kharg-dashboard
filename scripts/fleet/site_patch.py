"""Insert (or replace) the Fleet section in site/product/dashboard.html and zh-dashboard.html. Idempotent: the block between
<!-- FLEET:START --> / <!-- FLEET:END --> and the script between // FLEET-JS:START / // FLEET-JS:END are rewritten each run.
  python scripts/fleet/site_patch.py"""
import os, re
HERE = os.path.dirname(os.path.abspath(__file__)); PROD = os.path.join(HERE, '..', '..', 'site', 'product')

T = {
 'en': dict(
  nav='Fleet', title='Tanker fleet in Iranian waters',
  desc='Every tanker 220 m and longer in twelve Iranian zones, from Bushehr and Kharg to Gwatr, counted on radar and optical satellite images. '
       'When the count falls, tankers have left Iranian waters; when it rises, they have arrived or are staying.',
  all='All zones', tilesHead='Latest images', total='Tankers', vlcc='VLCC', w7='Change, 7 days', d30='Change, 30 days',
  sum='sum of the twelve zones', vs='vs ', t300='300 m and longer', chart='Tankers in Iranian waters, by week',
  chartDesc='Weekly average of the daily fleet, by size class.', chartZone='Weekly average of every count in the week, by size class.',
  tbl='Day by day', tblDesc='Days on which a new image changed the count: the fleet by size and the change since the day before.',
  tblZone='Each count, newest first.', thDate='Date', thTotal='Total', thChange='Change', thImg='Image', radar='radar', optical='optical',
  pay='Day-by-day fleet — paid plan only', paySub='Every count by zone and size class is available on the full plan.', req='Request full access →',
  note='Tankers 220 m and longer, at anchor or under way, in twelve zones: '
       'Bushehr, Kharg, Assaluyeh, Lavan, Kish – Lengeh, Sirri, Qeshm / Hengam, Bandar Abbas (with Larak and Hormuz), east of Larak, Jask, Chabahar, Gwatr. '
       'Counted on Sentinel-1 radar in every zone, and also on Sentinel-2 optical images at Kharg, Bandar Abbas, Jask and Chabahar. '
       'Outside those four roadsteads ships within 800 m of the shore (berths, harbours) are not included. '
       'Length is rounded up to the next 10 m: VLCC 300 m and longer, Suezmax 260–290 m, Aframax 240–250 m, Panamax 220–230 m. '
       'Each zone counts as the middle of its last three images within 12 days, so one image more or less does not move the fleet; a single image far off both neighbours is left out. The fleet is the sum of the zones; a day’s change is the sum of the zones’ changes.',
  from_='Series from ', upd='Updated ', locale='en-GB', weekOf='Week of ',
  zones=dict(kharg='Kharg', bushehr='Bushehr', assaluyeh='Assaluyeh', lavan='Lavan', kish_lengeh='Kish – Lengeh', sirri='Sirri',
             qeshm='Qeshm / Hengam', bandar_abbas='Bandar Abbas', larak_east='East of Larak', jask='Jask', chabahar='Chabahar', gwatr='Gwatr'),
 ),
 'zh': dict(
  nav='油轮船队', title='伊朗水域的油轮船队',
  desc='从布什尔、哈尔格到瓜塔尔，伊朗十二个水域内所有220米及以上油轮，依据卫星图像计数。数量下降表示油轮驶离伊朗水域；上升表示油轮到达或滞留。',
  all='全部水域', tilesHead='最新图像', total='油轮', vlcc='VLCC', w7='7天变化', d30='30天变化',
  sum='十二个水域合计', vs='相比 ', t300='300米及以上', chart='伊朗水域油轮数量（每周）',
  chartDesc='每日船队数量的每周平均值，按船型分列。', chartZone='按船型分列的每周平均值。',
  tbl='逐日数据', tblDesc='新图像改变计数的日期：按船型分列的船队数量及与前一天相比的变化。',
  tblZone='每次计数，最新在前。', thDate='日期', thTotal='总计', thChange='变化', thImg='图像', radar='雷达', optical='光学',
  pay='逐日船队数据 — 仅限付费版', paySub='完整版提供按水域和船型分列的每次计数。', req='申请完整访问 →',
  note='统计锚泊或航行中的220米及以上油轮，覆盖十二个水域：布什尔、哈尔格、阿萨卢耶、拉万、基什—伦格、锡里、格什姆/亨加姆、阿巴斯港（含拉腊克和霍尔木兹）、拉腊克以东、贾斯克、恰巴哈尔、瓜塔尔。'
       '所有水域使用Sentinel-1雷达图像，哈尔格、阿巴斯港、贾斯克和恰巴哈尔另加Sentinel-2光学图像。这四个锚地以外，距岸800米以内的船只（泊位、港口）不计入。'
       '船长向上取整到10米：VLCC 300米及以上，Suezmax 260–290米，Aframax 240–250米，Panamax 220–230米。每个水域取12天内最近三张图像的中间值，单张图像不会改变船队数量；与前后两张图像相差悬殊的单张图像不计入。船队为各水域之和，当日变化为各水域变化之和。',
  from_='数据始于 ', upd='更新于 ', locale='zh-CN', weekOf='当周：',
  zones=dict(kharg='哈尔格', bushehr='布什尔', assaluyeh='阿萨卢耶', lavan='拉万', kish_lengeh='基什—伦格', sirri='锡里',
             qeshm='格什姆/亨加姆', bandar_abbas='阿巴斯港', larak_east='拉腊克以东', jask='贾斯克', chabahar='恰巴哈尔', gwatr='瓜塔尔'),
 ),
}


def section(t):
    tile = lambda lab, idv, sub_id, sub, color='var(--text)': f'''
                <div>
                    <div style="font-size:0.72rem;color:var(--muted);margin-bottom:0.25rem">{lab}</div>
                    <div style="font-size:2rem;font-weight:700;color:{color};font-family:Archivo,sans-serif" id="{idv}">—</div>
                    <div style="font-size:0.7rem;color:var(--muted)" id="{sub_id}">{sub}</div>
                </div>'''
    return f'''<!-- FLEET:START -->
    <div class="section" id="sec-fleet">
        <div class="sec-title">{t['title']}</div>
        <p class="sec-desc">{t['desc']}</p>
        <div style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:1rem" id="fl-zone-btns"></div>
        <div style="border-top:1.5px solid #000;padding:1.25rem 0 1rem;margin-bottom:1.25rem;">
            <div style="font-size:0.72rem;color:var(--muted);margin-bottom:0.75rem" id="fl-tiles-head">{t['tilesHead']}</div>
            <div style="display:flex;gap:2rem;flex-wrap:wrap;">{tile(t['total'], 'fl-total', 'fl-date', '—', 'var(--accent)')}{tile(t['vlcc'], 'fl-vlcc', 'fl-vlcc-sub', t['t300'])}{tile(t['w7'], 'fl-w7', 'fl-w7-sub', '—')}{tile(t['d30'], 'fl-d30', 'fl-d30-sub', '—')}
            </div>
        </div>
        <div style="border-top:1.5px solid #000;padding:1.25rem 0 1rem;margin-bottom:1.25rem;">
            <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem;flex-wrap:wrap;gap:0.5rem;">
                <div><div class="chart-ttl" id="fl-chart-ttl">{t['chart']}</div><p class="chart-desc" id="fl-chart-desc">{t['chartDesc']}</p></div>
                <div style="display:flex;gap:4px" id="fl-range-btns">
                    <button class="aq-rbtn" data-r="3m">3M</button><button class="aq-rbtn" data-r="6m">6M</button>
                    <button class="aq-rbtn" data-r="1y">1Y</button><button class="aq-rbtn aq-rbtn-active" data-r="all">ALL</button>
                </div>
            </div>
            <div style="position:relative;height:300px"><canvas id="flChart"></canvas></div>
            <div style="font-size:0.72rem;color:var(--dim);margin-top:0.75rem;line-height:1.6" id="fl-note">{t['note']}</div>
        </div>
        <div style="position:relative;" id="fl-table-wrap">
            <div style="border-top:1.5px solid #000;padding:1.25rem 0 1rem;">
                <div style="margin-bottom:1rem"><div class="chart-ttl" id="fl-tbl-ttl">{t['tbl']}</div><p class="chart-desc" id="fl-tbl-desc">{t['tblDesc']}</p></div>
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


def script(t):
    import json
    J = json.dumps(t, ensure_ascii=False)
    return '''// FLEET-JS:START
// Fleet: /data/fleet.json (scripts/fleet/fleet.py). daily = [date, total, vlcc, suez, afra, pmax, d_total, d_vlcc, d_suez, d_afra, d_pmax,
// zones_fresh, zones_total] for the whole fleet; series[zone] = [date, sensor, total, vlcc, suez, afra, pmax] per image.
const FL_T = ''' + J + ''';
const FL_CLS = ['vlcc','suez','afra','pmax'], FL_LAB = {vlcc:'VLCC', suez:'Suezmax', afra:'Aframax', pmax:'Panamax'};
const FL_COL = { vlcc:'#000000', suez:'#4d4d4d', afra:'#8c8c8c', pmax:'#c9c9c9' };
const FL_ZONES = ['bushehr','kharg','assaluyeh','lavan','kish_lengeh','sirri','qeshm','bandar_abbas','larak_east','jask','chabahar','gwatr'];
let _flD = null, _flZone = 'all', _flRange = 'all', _flChart = null, _flInited = false;
function flDate(s, y) { try { return new Date(s + 'T00:00:00Z').toLocaleDateString(FL_T.locale, Object.assign({day:'numeric', month:'short', timeZone:'UTC'}, y === false ? {} : {year:'numeric'})); } catch (e) { return s; } }
function flSet(id, v) { const e = document.getElementById(id); if (e) e.textContent = v; }
function flSigned(v) { return v === null || v === undefined ? '—' : (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v); }
function flRows() {   // [{date, total, vlcc, suez, afra, pmax, change, sensor}]
  if (_flZone === 'all') return _flD.daily.map(r => ({date:r[0], total:r[1], vlcc:r[2], suez:r[3], afra:r[4], pmax:r[5], change:r[6]}));
  return (_flD.series[_flZone] || []).map((r, i, a) => ({date:r[0], sensor:r[1], total:r[2], vlcc:r[3], suez:r[4], afra:r[5], pmax:r[6], change: i ? r[2] - a[i-1][2] : null}));
}
function flAt(rows, days) {   // value of the series `days` before its last date (last row on or before that day)
  if (!rows.length) return null;
  const c = new Date(rows[rows.length-1].date + 'T00:00:00Z'); c.setUTCDate(c.getUTCDate() - days); const cs = c.toISOString().slice(0,10);
  let v = null; for (const r of rows) { if (r.date <= cs) v = r; else break; } return v;
}
function flWeekly(rows) {
  const m = new Map();
  rows.forEach(r => { const d = new Date(r.date + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7)); const w = d.toISOString().slice(0,10);
    let a = m.get(w); if (!a) { a = {week:w, n:0, vlcc:0, suez:0, afra:0, pmax:0}; m.set(w, a); } a.n++; FL_CLS.forEach(k => a[k] += r[k] || 0); });
  const out = [...m.values()].sort((a, b) => a.week < b.week ? -1 : 1);
  out.forEach(a => { FL_CLS.forEach(k => a[k] = a[k] / a.n); a.total = FL_CLS.reduce((s, k) => s + a[k], 0); });
  if (_flRange === 'all' || !out.length) return out;
  const c = new Date(out[out.length-1].week + 'T00:00:00Z'); c.setUTCMonth(c.getUTCMonth() - ({'3m':3,'6m':6,'1y':12}[_flRange] || 12));
  const cs = c.toISOString().slice(0,10); return out.filter(w => w.week > cs);
}
function flDraw() {
  const cv = document.getElementById('flChart'); if (!cv || !_flD || typeof Chart === 'undefined') return;
  const weeks = flWeekly(flRows());
  flSet('fl-chart-ttl', _flZone === 'all' ? FL_T.chart : FL_T.zones[_flZone]);
  flSet('fl-chart-desc', _flZone === 'all' ? FL_T.chartDesc : FL_T.chartZone);
  if (_flChart) { _flChart.destroy(); _flChart = null; }
  _flChart = new Chart(cv.getContext('2d'), { type:'bar',
    data: { labels: weeks.map(w => w.week), datasets: FL_CLS.map(k => ({ label: FL_LAB[k], data: weeks.map(w => Math.round(w[k] * 10) / 10), backgroundColor: FL_COL[k], stack:'f', barPercentage:0.92, categoryPercentage:0.92 })) },
    options: { responsive:true, maintainAspectRatio:false, animation:false, interaction:{mode:'index', intersect:false},
      scales: { x:{ stacked:true, ticks:{ maxRotation:0, autoSkip:true, maxTicksLimit:8, callback: function (v) { return flDate(this.getLabelForValue(v), weeks.length > 30); } } }, y:{ stacked:true, beginAtZero:true, ticks:{precision:0} } },
      plugins: { legend:{position:'top', align:'start'}, tooltip:{ callbacks:{ title: it => it.length ? FL_T.weekOf + flDate(weeks[it[0].dataIndex].week) : '',
        label: c => ' ' + c.dataset.label + ': ' + c.raw.toFixed(1), footer: it => it.length ? 'Σ ' + weeks[it[0].dataIndex].total.toFixed(1) : '' } } } } });
}
function flTiles() {
  const rows = flRows(); if (!rows.length) return; const L = rows[rows.length - 1];
  flSet('fl-total', L.total); flSet('fl-vlcc', L.vlcc);
  if (_flZone === 'all') {
    const zs = _flD.zones.map(z => z.date).sort();
    flSet('fl-tiles-head', FL_T.tilesHead + ' · ' + flDate(zs[0], false) + ' – ' + flDate(zs[zs.length-1]));
    flSet('fl-date', FL_T.sum);
  } else {
    flSet('fl-tiles-head', FL_T.tilesHead + ' · ' + FL_T.zones[_flZone]);
    flSet('fl-date', flDate(L.date) + ' · ' + (L.sensor === 's1' ? FL_T.radar : FL_T.optical));
  }
  const a7 = flAt(rows, 7), a30 = flAt(rows, 30);
  flSet('fl-w7', a7 ? flSigned(L.total - a7.total) : '—'); flSet('fl-w7-sub', a7 ? FL_T.vs + flDate(a7.date) : '—');
  flSet('fl-d30', a30 ? flSigned(L.total - a30.total) : '—'); flSet('fl-d30-sub', a30 ? FL_T.vs + flDate(a30.date) : '—');
}
function flTable() {
  const tb = document.getElementById('fl-table'); if (!tb) return;
  const all = _flZone === 'all';
  let rows = flRows(); if (all) rows = rows.filter((r, i) => i && r.change); rows = rows.slice().reverse().slice(0, 90);
  flSet('fl-tbl-desc', all ? FL_T.tblDesc : FL_T.tblZone);
  const th = 'padding:0.4rem 0.6rem;font-weight:500', td = 'padding:0.35rem 0.6rem;text-align:right';
  tb.querySelector('thead').innerHTML = `<tr style="color:var(--dim);text-align:right;border-bottom:1px solid var(--border);"><th style="text-align:left;${th}">${FL_T.thDate}</th>` +
    (all ? '' : `<th style="text-align:left;${th}">${FL_T.thImg}</th>`) + `<th style="${th}">${FL_T.thTotal}</th>` + FL_CLS.map(k => `<th style="${th}">${FL_LAB[k]}</th>`).join('') + `<th style="${th}">${FL_T.thChange}</th></tr>`;
  tb.querySelector('tbody').innerHTML = rows.map(r => `<tr style="border-bottom:1px solid rgba(0,0,0,0.064);"><td style="padding:0.35rem 0.6rem;color:var(--muted);white-space:nowrap">${r.date}</td>` +
    (all ? '' : `<td style="padding:0.35rem 0.6rem;color:var(--muted)">${r.sensor === 's1' ? FL_T.radar : FL_T.optical}</td>`) +
    `<td style="${td};font-weight:600">${r.total}</td>` + FL_CLS.map(k => `<td style="${td}">${r[k]}</td>`).join('') + `<td style="${td}">${flSigned(r.change)}</td></tr>`).join('');
}
function flRender() { flTiles(); flTable(); flDraw(); }
async function initFleet() {
  if (_flInited) { flDraw(); return; }
  try { _flD = await fetch('/data/fleet.json?v=' + Date.now()).then(r => { if (!r.ok) throw new Error('fleet.json ' + r.status); return r.json(); }); } catch (e) { return; }
  if (!_flD || !_flD.daily || !_flD.daily.length) return;
  _flInited = true;
  const have = FL_ZONES.filter(z => _flD.series && _flD.series[z] && _flD.series[z].length);
  const zb = document.getElementById('fl-zone-btns');
  zb.innerHTML = `<button class="aq-rbtn" data-z="all">${FL_T.all}</button>` + have.map(z => `<button class="aq-rbtn" data-z="${z}">${FL_T.zones[z]}</button>`).join('');
  const mark = () => zb.querySelectorAll('.aq-rbtn').forEach(b => b.classList.toggle('aq-rbtn-active', b.dataset.z === _flZone)); mark();
  zb.addEventListener('click', e => { const b = e.target.closest('[data-z]'); if (!b) return; _flZone = b.dataset.z; mark(); flRender(); });
  const rb = document.getElementById('fl-range-btns');
  rb.addEventListener('click', e => { const b = e.target.closest('[data-r]'); if (!b) return; rb.querySelectorAll('.aq-rbtn').forEach(x => x.classList.toggle('aq-rbtn-active', x === b)); _flRange = b.dataset.r; flDraw(); });
  flSet('fl-note', FL_T.note + (_flD.history_from ? ' ' + FL_T.from_ + flDate(_flD.history_from) + '.' : '') + (_flD.generated ? ' ' + FL_T.upd + flDate(_flD.generated.slice(0,10)) + '.' : ''));
  flRender();
  if (typeof _userTier !== 'undefined' && _userTier === 'trial') { const pw = document.getElementById('fl-paywall'); if (pw) pw.style.display = 'flex'; }
}
// FLEET-JS:END
'''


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

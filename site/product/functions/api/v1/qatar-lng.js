import { verifyApiKey, apiError, apiJson, apiCsv } from '../_auth.js';

// Ships at the six LNG berths of Ras Laffan, Qatar.
// ?by=pass (default): one row per satellite pass | week | month: average ships at berth
const COLS = {
  pass:  ['date','time_utc','sensor','ships','berth_1','berth_2','berth_3','berth_4','berth_5','berth_6'],
  week:  ['week_start','avg_ships','passes'],
  month: ['month','avg_ships','passes'],
};

export async function onRequest(context) {
  const { request } = context;
  if (request.method === 'OPTIONS') return new Response(null, { status: 204, headers: { 'Access-Control-Allow-Origin': '*' } });

  const auth = await verifyApiKey(request, context.env);
  if (!auth.ok) return apiError(auth.error);

  const url = new URL(request.url);
  const from = url.searchParams.get('from');
  const to   = url.searchParams.get('to');
  const fmt  = url.searchParams.get('format') || 'json';
  const by   = (url.searchParams.get('by') || 'pass').toLowerCase();
  if (!COLS[by]) return apiError(`Unknown value by='${by}'. Use one of: ${Object.keys(COLS).join(', ')}`, 400);

  let json;
  try {
    const assetUrl = `${url.protocol}//${url.host}/data/lng_qatar.json`;
    json = await (await context.env.ASSETS.fetch(new Request(assetUrl))).json();
  } catch { return apiError('Data unavailable', 503); }

  const src = { pass: json.passes, week: json.weekly, month: json.monthly }[by] || [];
  let rows = src.map(r => Object.fromEntries(COLS[by].map((c, i) =>
    [c, by === 'pass' && i > 3 ? (r[4][i - 4] ?? null) : (r[i] ?? null)])));
  const key = COLS[by][0], cut = s => by === 'month' ? s.slice(0, 7) : s;
  if (from) rows = rows.filter(r => r[key] >= cut(from));
  if (to)   rows = rows.filter(r => r[key] <= cut(to));

  if (fmt === 'csv') return apiCsv(rows, COLS[by]);
  return apiJson({ updated: json.updated, by, berths: json.berths, count: rows.length, records: rows });
}

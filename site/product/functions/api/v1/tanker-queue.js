import { verifyApiKey, apiError, apiJson, apiCsv } from '../_auth.js';

// Tankers of 220 m and longer at anchor, one value per port per day.
// ?port=kharg (default) | bandar_abbas | jask | chabahar
const COLS = ['date','vlcc','suezmax','aframax','panamax','total','new','gone','long','reviewed'];
const PORTS = ['kharg','bandar_abbas','jask','chabahar'];

export async function onRequest(context) {
  const { request } = context;
  if (request.method === 'OPTIONS') return new Response(null, { status: 204, headers: { 'Access-Control-Allow-Origin': '*' } });

  const auth = await verifyApiKey(request, context.env);
  if (!auth.ok) return apiError(auth.error);

  const url = new URL(request.url);
  const from = url.searchParams.get('from');
  const to   = url.searchParams.get('to');
  const fmt  = url.searchParams.get('format') || 'json';
  const port = (url.searchParams.get('port') || 'kharg').toLowerCase();

  let json;
  try {
    const assetUrl = `${url.protocol}//${url.host}/data/anchorage.json`;
    json = await (await context.env.ASSETS.fetch(new Request(assetUrl))).json();
  } catch { return apiError('Data unavailable', 503); }

  const ports = (json.ports || []).map(p => p.key);
  const known = ports.length ? ports : PORTS;
  if (!known.includes(port)) return apiError(`Unknown port '${port}'. Use one of: ${known.join(', ')}`, 400);

  let src = json.series && json.series[port];
  if (!src) {
    // Older file without per-port series: Kharg only, from the legacy records.
    if (port !== 'kharg') return apiError('Data unavailable', 503);
    src = (json.records || []).map(r => ({
      date: r.date, vlcc: r.vlcc, suezmax: r.suezmax ?? r.suezaframax, aframax: r.aframax ?? null,
      panamax: r.panamax ?? r.small, total: r.total, new: r.arrived, gone: r.departed, long: null, reviewed: null,
    }));
  }

  let rows = src.map(r => ({
    date: r.date, vlcc: r.vlcc ?? null, suezmax: r.suezmax ?? null, aframax: r.aframax ?? null,
    panamax: r.panamax ?? null, total: r.total ?? null, new: r.new ?? null, gone: r.gone ?? null,
    long: r.long ?? null, reviewed: r.reviewed ?? null,
  }));
  if (from) rows = rows.filter(r => r.date >= from);
  if (to)   rows = rows.filter(r => r.date <= to);

  if (fmt === 'csv') return apiCsv(rows, COLS);
  return apiJson({ updated: json.updated, port, classes: json.classes, method: json.method, count: rows.length, records: rows });
}

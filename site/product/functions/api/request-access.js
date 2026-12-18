// POST /api/request-access — a visitor on oilradar.io/access asks for a trial link (card, 7 days free),
// the payment link, or Pro access.
// Nothing is charged and nothing is stored here: the request goes to the OilRadar Telegram
// chat (TG_BOT → TG_CHAT) and the link is sent by hand.
// Not gated by TG_ALL (lib/telegram.js): every request must reach the chat.

const TIERS = {
  trial:      { head: '🆓 Trial request · $0',           line: '7 days free with a card, then Individual $150/mo' },
  individual: { head: '💳 Payment link request · $150', line: 'Individual · $150/mo or $1,500/yr' },
  pro:        { head: '🏢 Pro access request · $1,500',  line: 'Pro · $1,500/mo or $15,000/yr' },
};
const ROLES = {
  trader:     'Independent trader',
  analyst:    'Analyst',
  journalist: 'Journalist',
  desk:       'Fund or trading desk',
  other:      'Other',
};
const ORIGINS = ['https://oilradar.io', 'https://www.oilradar.io', 'https://app.oilradar.io'];
const LOCAL = /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export async function onRequest({ request, env }) {
  if (request.method !== 'POST') return json({ ok: false, error: 'Method not allowed' }, 405);

  const origin = request.headers.get('Origin') || '';
  if (!ORIGINS.includes(origin) && !LOCAL.test(origin)) return json({ ok: false, error: 'Forbidden' }, 403);

  let b;
  try { b = await request.json(); } catch { return json({ ok: false, error: 'Invalid request' }, 400); }

  if (b.website) return json({ ok: true });   // honeypot: bots fill the hidden field

  const email = clip(b.email, 200).toLowerCase();
  if (!EMAIL.test(email)) return json({ ok: false, error: 'Please enter a valid email.' }, 400);

  if (!env.TG_BOT || !env.TG_CHAT) {
    console.error('FATAL: TG_BOT or TG_CHAT is not set, access request lost:', email);
    return json({ ok: false, error: 'Server configuration error' }, 500);
  }

  const tier = TIERS[b.tier] ? b.tier : 'individual';
  const role = ROLES[b.role] || '';
  const button = /^[a-z_]{1,40}$/.test(String(b.button || '')) ? b.button : '';
  const utm  = ['utm_source', 'utm_medium', 'utm_campaign']
    .map(k => clip(b[k], 80)).filter(Boolean).join(' / ');
  const ref  = refHost(b.referrer);
  const country = request.cf?.country || '';

  const lines = [
    TIERS[tier].head,
    TIERS[tier].line,
    email,
    role && `Role: ${role}`,
    button && `Button: ${button}`,
    utm && `UTM: ${utm}`,
    ref && `From: ${ref}`,
    country && `Country: ${country}`,
    new Date().toISOString().slice(0, 16).replace('T', ' ') + ' UTC',
  ].filter(Boolean);

  const tg = await fetch(`https://api.telegram.org/bot${env.TG_BOT}/sendMessage`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ chat_id: env.TG_CHAT, text: lines.join('\n'), disable_web_page_preview: true }),
  }).catch(e => ({ ok: false, status: 0, text: async () => String(e) }));

  if (!tg.ok) {
    console.error('Telegram error', tg.status, await tg.text(), 'access request:', email, tier);
    return json({ ok: false, error: 'Could not send the request' }, 502);
  }
  return json({ ok: true });
}

function clip(v, n) {
  return String(v ?? '').replace(/[\u0000-\u001f]/g, ' ').trim().slice(0, n);
}

function refHost(r) {
  try { return r ? new URL(String(r)).hostname : ''; } catch { return ''; }
}

function json(obj, status = 200) {
  return new Response(JSON.stringify(obj), {
    status, headers: { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' },
  });
}

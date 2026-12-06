// Signed session cookie.
// Token = base64url(JSON payload) + "." + base64url(HMAC-SHA256(payload, key))
// Key is derived from env.API_SECRET with a "session:" prefix, so a session
// signature can never be reused as an API key and vice versa.

const enc = new TextEncoder();

function b64urlEncode(bytes) {
  let bin = '';
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function b64urlDecode(str) {
  const b64 = str.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((str.length + 3) % 4);
  const bin = atob(b64);
  return Uint8Array.from(bin, c => c.charCodeAt(0));
}

async function hmacKey(env) {
  const secret = env?.API_SECRET;
  if (!secret) throw new Error('API_SECRET not set');
  return crypto.subtle.importKey(
    'raw', enc.encode('session:' + secret),
    { name: 'HMAC', hash: 'SHA-256' }, false, ['sign', 'verify']
  );
}

export async function signSession(data, env) {
  const body = b64urlEncode(enc.encode(JSON.stringify(data)));
  const sig = await crypto.subtle.sign('HMAC', await hmacKey(env), enc.encode(body));
  return body + '.' + b64urlEncode(new Uint8Array(sig));
}

// Returns the payload if the signature is valid and not expired, else null.
export async function verifySession(token, env) {
  if (!token || typeof token !== 'string') return null;
  const dot = token.indexOf('.');
  if (dot < 1 || dot !== token.lastIndexOf('.')) return null;
  const body = token.slice(0, dot);
  try {
    const ok = await crypto.subtle.verify(
      'HMAC', await hmacKey(env), b64urlDecode(token.slice(dot + 1)), enc.encode(body)
    );
    if (!ok) return null;
    const data = JSON.parse(new TextDecoder().decode(b64urlDecode(body)));
    if (!data || typeof data.email !== 'string' || !data.email) return null;
    if (!data.exp || data.exp < Date.now()) return null;
    return data;
  } catch {
    return null;
  }
}

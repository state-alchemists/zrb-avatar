// Resumable, stall-detecting VRM model downloader and outfit notes fetcher.

const MB = 1024 * 1024;
export const inMB = bytes => (bytes / MB).toFixed(1);
export const STALL_MS = 15000; // no bytes for this long is a stall, not a slow line
export const STALL_TRIES = 6; // each stall asks for remaining bytes via Range header

function joined({ pieces, got }) {
  const bytes = new Uint8Array(got);
  let at = 0;
  for (const piece of pieces) {
    bytes.set(piece, at);
    at += piece.byteLength;
  }
  return bytes.buffer;
}

async function onePiece(res, whole, say) {
  const piece = new Uint8Array(await res.arrayBuffer());
  whole.pieces.push(piece);
  say(whole.got += piece.byteLength, whole.total);
  return !whole.total || whole.got >= whole.total;
}

async function drain(res, whole, say, stallMs = STALL_MS) {
  const reader = res.body.getReader();
  let timer, quiet = false;
  const arm = () => {
    clearTimeout(timer);
    timer = setTimeout(() => {
      quiet = true;
      reader.cancel().catch(() => {});
    }, stallMs);
  };
  arm();
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      arm();
      whole.pieces.push(value);
      say(whole.got += value.byteLength, whole.total);
    }
  } finally {
    clearTimeout(timer);
  }
  return !quiet && (!whole.total || whole.got >= whole.total);
}

async function readAttempt(url, whole, say, stallMs = STALL_MS) {
  const from = whole.got;
  const res = await fetch(url, from ? { headers: { Range: `bytes=${from}-` } } : undefined);
  if (!res.ok) throw new Error(`${res.status} ${res.statusText || 'refused'}`);
  if (from && res.status !== 206) {
    whole.pieces = [];
    whole.got = 0;
  }
  const length = Number(res.headers.get('Content-Length')) || 0;
  whole.total = from && res.status === 206 ? from + length : length;
  say(whole.got, whole.total);
  if (!res.body) return onePiece(res, whole, say);
  return drain(res, whole, say, stallMs);
}

export async function fetchBytes(url, say, { stallMs = STALL_MS, stallTries = STALL_TRIES } = {}) {
  const whole = { pieces: [], got: 0, total: 0 };
  for (let tries = 0; tries < stallTries; tries++) {
    if (await readAttempt(url, whole, say, stallMs)) return joined(whole);
  }
  throw new Error(`the download stalled at ${inMB(whole.got)}${whole.total ? ` of ${inMB(whole.total)}` : ''} MB`);
}

export async function loadVRM(name, { loader, holdAwake, setStatusLine }) {
  holdAwake('load', true);
  try {
    const bytes = await fetchBytes(
      `${encodeURIComponent(name)}.vrm`,
      (got, total) => setStatusLine(`loading ${name}: ${inMB(got)}${total ? ` of ${inMB(total)}` : ''} MB`),
    );
    setStatusLine(`loading ${name}: drawing…`);
    const vrm = (await loader.parseAsync(bytes, '')).userData.vrm;
    if (!vrm) throw new Error('it is not a VRM');
    return vrm;
  } finally {
    holdAwake('load', false);
  }
}

export async function loadCovers(name) {
  const notes = await fetch(`${encodeURIComponent(name)}.json`)
    .then(r => (r.ok ? r.json() : null)).catch(() => null);
  return Array.isArray(notes?.covers) ? notes.covers.filter(c => typeof c === 'string') : [];
}

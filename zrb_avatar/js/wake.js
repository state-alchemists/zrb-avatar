// Reference-counted Screen Wake Lock manager and persistent `stays-lit` preference.
// Holds the screen awake only while at least one reason is active (`load`, `mic`, `voice`, `lit`).

const LIT_KEY = 'zrb-avatar.stays-lit';

function rememberedLit() {
  try { return localStorage.getItem(LIT_KEY) === '1'; } catch { return false; }
}

function rememberLit(on) {
  try { localStorage.setItem(LIT_KEY, on ? '1' : '0'); } catch {}
}

export function createWakeLock() {
  let wakeLock = null;
  let keepsAwake = false;
  const awakeFor = new Set();

  async function askAwake() {
    if (!keepsAwake || document.visibilityState !== 'visible' || !navigator.wakeLock) return;
    try {
      wakeLock = await navigator.wakeLock.request('screen');
    } catch {
      wakeLock = null;
    }
  }

  async function wakeUp() {
    if (keepsAwake) return;
    keepsAwake = true;
    addEventListener('visibilitychange', askAwake);
    await askAwake();
  }

  function sleepAgain() {
    if (!keepsAwake) return;
    keepsAwake = false;
    removeEventListener('visibilitychange', askAwake);
    const held = wakeLock;
    wakeLock = null;
    Promise.resolve(held?.release()).catch(() => {});
  }

  function syncAwake() {
    if (awakeFor.size) wakeUp();
    else sleepAgain();
  }

  function holdAwake(reason, on) {
    if (on) awakeFor.add(reason);
    else awakeFor.delete(reason);
    syncAwake();
  }

  let wantsLit = rememberedLit();
  holdAwake('lit', wantsLit);

  return {
    get wantsLit() { return wantsLit; },
    holdAwake,
    toggleLit() {
      wantsLit = !wantsLit;
      rememberLit(wantsLit);
      holdAwake('lit', wantsLit);
      return wantsLit;
    },
  };
}

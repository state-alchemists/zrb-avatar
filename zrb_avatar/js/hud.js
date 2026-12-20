// Subtitle captioning, state label, and desktop app control-row positioning beside her feet.
import * as THREE from 'three';

const STANCE_BONES = ['hips', 'leftFoot', 'rightFoot'];
const CONTROLS_GAP = 8; // px between her and the row, and between the row and an edge of the screen
const DRIFT = 24; // px she may move before the row is put down again
const CROSS_ROOM = 64; // px more room the other side needs before the row crosses her
const PLACE_MS = 250; // she moves when the camera does, and a button does not need every frame

export function createHud({
  subtitleEl,
  stateLabel,
  controlsRow,
  choicePanel,
  camera,
  freeHeight,
  getHer,
  getState,
  hasError,
}) {
  let subtitleHold = 0, subtitleTimer = 0, statusText = '', sentenceUp = false, clearPending = false;
  const herPoint = new THREE.Vector3();
  let placedAt = 0;
  let placed = null;

  function shownRect() {
    const availLeft = screen.availLeft ?? 0, availTop = screen.availTop ?? 0;
    const availWidth = screen.availWidth || innerWidth, availHeight = screen.availHeight || innerHeight;
    return {
      left: Math.max(0, availLeft - screenX),
      top: Math.max(0, availTop - screenY),
      right: innerWidth - Math.max(0, screenX + innerWidth - (availLeft + availWidth)),
      bottom: innerHeight - Math.max(0, screenY + innerHeight - (availTop + availHeight)),
    };
  }

  function placeSubtitle() {
    const shown = shownRect();
    const visible = Math.max(1, shown.right - shown.left);
    subtitleEl.style.left = `${Math.round(shown.left + visible / 2)}px`;
    subtitleEl.style.maxWidth = `min(${Math.round(visible * 0.92)}px, 40em)`;
    const inset = Math.max(0, innerHeight - shown.bottom);
    const foot = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--bottom-h')) || 0;
    const row = controlsRow?.classList.contains('placed') ? controlsRow.getBoundingClientRect() : null;
    const height = subtitleEl.offsetHeight || 0;
    const underRow = row ? innerHeight - row.bottom - CONTROLS_GAP - height : -Infinity;
    const aboveRow = row ? Math.max(0, innerHeight - row.top) + 10 : 0;
    const aboveFoot = Math.max(30 + inset, foot + 12, aboveRow);
    subtitleEl.style.bottom = `${Math.round(Math.max(4, underRow >= 4 ? underRow : aboveFoot))}px`;
  }

  function stance() {
    const h = getHer()?.vrm.humanoid;
    if (!h) return null;
    const width = innerWidth, height = freeHeight();
    let left = Infinity, right = -Infinity, bottom = -Infinity;
    for (const name of STANCE_BONES) {
      const bone = h.getNormalizedBoneNode(name);
      if (!bone) continue;
      bone.getWorldPosition(herPoint).project(camera);
      const x = (herPoint.x + 1) / 2 * width, y = (1 - herPoint.y) / 2 * height;
      left = Math.min(left, x);
      right = Math.max(right, x);
      bottom = Math.max(bottom, y);
    }
    return Number.isFinite(left) ? { left, right, bottom } : null;
  }

  function sideFor(room) {
    if (!placed) return room.right >= room.left ? 'right' : 'left';
    if (placed.side === 'right' && room.left > room.right + CROSS_ROOM) return 'left';
    if (placed.side === 'left' && room.right > room.left + CROSS_ROOM) return 'right';
    return placed.side;
  }

  function placeChoice() {
    if (!choicePanel || choicePanel.hidden || !document.documentElement.classList.contains('app')) return;
    const shown = shownRect();
    const width = Math.max(120, Math.round(shown.right - shown.left - CONTROLS_GAP * 2));
    const maxHeight = Math.max(120, Math.round(shown.bottom - shown.top - CONTROLS_GAP * 2));
    const bottom = Math.max(CONTROLS_GAP, Math.round(innerHeight - shown.bottom + CONTROLS_GAP));
    choicePanel.style.left = `${Math.round(shown.left + CONTROLS_GAP)}px`;
    choicePanel.style.right = 'auto';
    choicePanel.style.width = `${width}px`;
    choicePanel.style.bottom = `${bottom}px`;
    choicePanel.style.maxHeight = `${maxHeight}px`;
  }

  function placeControls(force) {
    if (!controlsRow || !document.documentElement.classList.contains('app')) return;
    const now = Date.now();
    if (!force && now - placedAt < PLACE_MS) return;
    placedAt = now;
    placeChoice();
    const body = stance();
    if (!body) return;
    const shown = shownRect();
    const rowWidth = controlsRow.offsetWidth, rowHeight = controlsRow.offsetHeight;
    const side = sideFor({ left: body.left - shown.left, right: shown.right - body.right });
    const x = side === 'right'
      ? Math.min(body.right + CONTROLS_GAP, shown.right - rowWidth - CONTROLS_GAP)
      : Math.max(body.left - CONTROLS_GAP - rowWidth, shown.left + CONTROLS_GAP);
    const y = Math.min(
      Math.max(body.bottom - rowHeight, shown.top + CONTROLS_GAP),
      shown.bottom - rowHeight - CONTROLS_GAP,
    );
    const settled = placed && placed.side === side
      && Math.abs(x - placed.x) <= DRIFT && Math.abs(y - placed.y) <= DRIFT;
    if (settled && !force) return;
    placed = { x, y, side };
    controlsRow.style.left = `${Math.round(x)}px`;
    controlsRow.style.top = `${Math.round(y)}px`;
    controlsRow.classList.add('placed');
  }

  function showStatus() {
    clearTimeout(subtitleTimer);
    subtitleTimer = 0;
    subtitleEl.textContent = statusText;
    placeSubtitle();
    subtitleEl.classList.add('on', 'status');
  }

  function hideSubtitle() {
    clearTimeout(subtitleTimer);
    subtitleTimer = 0;
    sentenceUp = false;
    clearPending = false;
    if (statusText) return showStatus();
    subtitleEl.classList.remove('on', 'status');
    subtitleEl.textContent = '';
  }

  function speechEnded() {
    if (!clearPending || getHer()?.expression.speaking) return;
    clearPending = false;
    const left = subtitleHold - Date.now();
    if (left > 200) subtitleTimer = setTimeout(hideSubtitle, left);
    else hideSubtitle();
  }

  function sayState() {
    if (hasError()) return;
    const state = getState();
    const said = statusText || (state === 'idle' ? '' : state);
    if (!stateLabel || stateLabel.textContent === said) return;
    stateLabel.textContent = said;
    placeControls(true);
  }

  function setStatus(text) {
    statusText = typeof text === 'string' ? text.trim() : '';
    sayState();
    if (sentenceUp) return;
    if (statusText) showStatus();
    else hideSubtitle();
  }

  function showSubtitle(msg) {
    if (msg.clear) {
      clearPending = true;
      return speechEnded();
    }
    const text = typeof msg.text === 'string' ? msg.text.trim() : '';
    if (!text) return hideSubtitle();
    subtitleEl.textContent = text;
    sentenceUp = true;
    clearPending = false;
    subtitleEl.classList.remove('status');
    if (typeof msg.size === 'number' && msg.size > 0) {
      subtitleEl.style.setProperty('--subtitle-size', `${msg.size}px`);
    }
    placeSubtitle();
    subtitleEl.classList.add('on');
    const hold = Math.max(1600, text.length * 55);
    subtitleHold = Date.now() + hold;
    clearTimeout(subtitleTimer);
    subtitleTimer = setTimeout(hideSubtitle, hold + 12000);
  }

  addEventListener('resize', placeSubtitle);
  addEventListener('resize', placeChoice);
  addEventListener('resize', () => placeControls(true));

  return {
    placeSubtitle,
    placeChoice,
    placeControls,
    sayState,
    setStatus,
    showSubtitle,
    hideSubtitle,
    speechEnded,
  };
}

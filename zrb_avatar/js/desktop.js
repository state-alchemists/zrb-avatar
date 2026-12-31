// In the desktop app: her window lets clicks through to whatever is behind it, except on her and on the
// controls at its foot, and she is dragged by her body. Whether the cursor is on her is the alpha of the
// pixel under it, read right after a frame is drawn; the app (app/main.js) ignores the mouse while it is
// neither. A drag only says when it starts and ends: the app moves the window with the cursor itself, as
// the page's own screen coordinates lag behind a window that is moving.
export function createDesktop(renderer, app) {
  if (!app?.hover) return { drawn() {}, takes: () => false, watch() {}, sync() {}, track() {} };
  const canvas = renderer.domElement, gl = renderer.getContext(), pixel = new Uint8Array(4);
  let probe = null, lastPoint = null, over = false, drag = false;
  // The window takes the mouse where she is, and a control is the second place it has to take it: a
  // press on the talk button or a choice option would otherwise be passed through to whatever is
  // behind the window, and a button nobody can press is not a control. Both places are one answer,
  // because the app asks one question -- and `over` stays hers alone, so a press on a control never
  // becomes a drag of the window.
  const watched = new Set(), hovered = new Set();
  let told = false;
  const tell = () => {
    const wants = over || hovered.size > 0;
    if (wants === told) return;
    app.hover(told = wants);
  };
  const isVisible = element => {
    if (element.isConnected === false || element.hidden) return false;
    if (typeof element.getBoundingClientRect === 'function') {
      const rect = element.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    }
    return true;
  };
  const containsPoint = (element, [x, y]) => {
    if (typeof element.getBoundingClientRect !== 'function') return false;
    const rect = element.getBoundingClientRect();
    return rect.width > 0 && rect.height > 0
      && x >= rect.left && x <= rect.right && y >= rect.top && y <= rect.bottom;
  };
  const sync = () => {
    if (lastPoint) {
      for (const element of watched) {
        if (isVisible(element) && containsPoint(element, lastPoint)) hovered.add(element);
        else hovered.delete(element);
      }
    } else {
      for (const element of hovered) {
        if (!isVisible(element)) hovered.delete(element);
      }
    }
    tell();
  };
  const hover = now => { if (now !== over) { over = now; tell(); } };
  const watch = elements => {
    for (const element of elements) {
      if (watched.has(element)) continue;
      watched.add(element);
      element.addEventListener('pointerenter', () => { hovered.add(element); tell(); });
      element.addEventListener('pointerleave', () => { hovered.delete(element); tell(); });
    }
  };
  // A press on her is the window's in the app: it moves her. js/main.js asks this before it hands the
  // same press to the camera, which took it as a finger and orbited her while the window slid — she
  // drifted as the window caught up a frame late, and at the screen's edge she turned with the cursor.
  // It answers for the whole press, not only its first event, so the answer does not depend on which
  // listener happens to run first.
  const takes = e => over && hovered.size === 0 && e.button === 0;

  addEventListener('pointermove', e => {
    lastPoint = [e.clientX, e.clientY];
    if (!drag) probe = lastPoint;
    if (e.target) {
      for (const element of watched) {
        const hit = !element.hidden && (element === e.target || Boolean(element.contains?.(e.target)));
        if (hit) hovered.add(element);
        else hovered.delete(element);
      }
      tell();
    }
  });
  document.addEventListener('pointerleave', () => {
    lastPoint = null;
    hovered.clear();
    if (!drag) over = false;
    tell();
  });
  canvas.addEventListener('pointerdown', e => {
    if (!takes(e) || drag) return;
    drag = true;
    app.drag(true);
    canvas.setPointerCapture(e.pointerId); // hears the release even off the window
  });
  const drop = () => { if (drag) app.drag(false); drag = false; };
  canvas.addEventListener('pointerup', drop);
  canvas.addEventListener('lostpointercapture', drop);

  // The app knows where the cursor is even when this window never hears it: Electron forwards moves
  // to a window that ignores the mouse, and that forwarding stops on some builds, which left her
  // drawing and unclickable -- no frame told the app the cursor was on her, so it never took the
  // mouse. A point from the app is the answer a pointermove would have given, so it walks the same
  // path: `probe` is what the next frame reads, and a control under it is found by its rect, because
  // there is no event target to ask. No point means the cursor left the window.
  const track = point => {
    if (!point) {
      lastPoint = null;
      hovered.clear();
      if (!drag) over = false;
      tell();
      return;
    }
    lastPoint = [point.x, point.y];
    if (!drag) probe = lastPoint;
    for (const element of watched) {
      if (isVisible(element) && containsPoint(element, lastPoint)) hovered.add(element);
      else hovered.delete(element);
    }
    tell();
  };

  return {
    takes,
    watch,
    sync,
    track,
    // After each render: is she under the cursor?
    drawn() {
      if (!probe) return;
      const ratio = renderer.getPixelRatio(), [x, y] = probe;
      probe = null;
      gl.readPixels(Math.floor(x * ratio), Math.floor(canvas.height - (y + 1) * ratio), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
      hover(pixel[3] > 16);
    },
  };
}

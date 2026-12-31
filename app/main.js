// The face as a small always-on-top, see-through desktop window.
// It only shows the page served by face.py. Arguments: a model name (rem -> rem.vrm) and/or a server URL.
const { app, BrowserWindow, ipcMain, screen } = require('electron');
const path = require('path');

const base = process.argv.find(a => a.startsWith('http')) || 'http://localhost:7777';
const model = process.argv.slice(1).find(a => /^[a-z0-9][\w-]*(\.vrm)?$/i.test(a))?.replace(/\.vrm$/i, ''); // rem or rem.vrm
// The token a guarded server wants, handed over in the environment by `zrb-avatar` rather than on
// the command line, which `ps` would show. This first load trades it for a cookie, and the page's
// own fetches and its event stream carry that from then on.
const token = process.env.ZRB_FACE_TOKEN || '';
const url = `${base}/?app${model ? `&model=${model}` : ''}${token ? `&token=${encodeURIComponent(token)}` : ''}`;
// The server may be any URL named on the command line, so its page is untrusted: it may size the
// window and nothing else. This is the one origin allowed to do that; the preload hands the bridge
// to that origin alone, and the resize handler checks the asker's own origin as well.
const origin = (() => { try { return new URL(base).origin; } catch { return null; } })();
const MIN_SIZE = 160; // the page's own smallest window
// She stands at the window's middle, and the window is a caption line wide rather than her own
// width. Keeping all of it on the screen therefore held her a half-window away from the edge;
// only her anchor has to stay on the display, and the transparent sides may hang past it. A
// tenth of the display's height is her half-width plus some air — js/framing.js makes her stand
// 45% of that height, and her body is about a quarter as wide as it is tall.
const EDGE_HOLD = 0.1;
// The left edge for a wanted centre: the centre is held EDGE_HOLD inside the work area, which
// is a negative x whenever the window is wider than twice that.
const anchorX = (centre, width, area) => {
  const hold = Math.min(Math.round(area.height * EDGE_HOLD), Math.floor(width / 2));
  const inside = Math.max(area.x + hold, Math.min(area.x + area.width - hold, centre));
  return Math.round(inside - width / 2);
};
// She stands 45% of the display tall and js/framing.js sizes the window to the reach of every clip
// rather than to her body, so the empty band under her feet is a fifth of the window and the one
// above her head about a quarter: measured on this 568x768 window, her feet 158 px above its bottom
// and her head top 205 px below its top. The bottom may therefore hang past the screen by that
// fifth, so she can stand on the very bottom edge.
//
// The top cannot: macOS will not place a window above the work area at all — asking for a negative y
// hands back the work area's top, by setBounds, setPosition or an animated move alike (checked on
// 26.6). So the window stops at the top edge and her head keeps the band above it. Getting her head
// to the very top would need the page to draw her shifted up inside a window that stays put; not
// built, and not worth it for the two hundred pixels it buys.
const EDGE_HANG_BOTTOM = 0.2; // her feet can reach the bottom edge, the window hanging below it
const anchorY = (y, height, area) => Math.round(Math.max(area.y,
  Math.min(area.y + area.height - height + Math.round(height * EDGE_HANG_BOTTOM), y)));
// Whether a point is on a rectangle. What has to be on a screen is her middle, not the window's
// rectangle, so this is what a stranded window is found by.
const holds = (area, point) =>
  point.x >= area.x && point.x < area.x + area.width && point.y >= area.y && point.y < area.y + area.height;
// Clicks pass through the window except on her. Linux can't forward the mouse to a window that
// ignores it, so there the page would never hear the cursor come back: the window takes clicks.
const PASS_THROUGH = process.platform === 'win32' || process.platform === 'darwin';
// How often the app reads the cursor itself. The page is told where the cursor is by the moves
// Electron forwards to a window that ignores the mouse, and on some builds those stop arriving: then
// no frame reports the cursor on her, the window never takes the mouse, and every press on her or on
// the row at her feet falls through to whatever is behind. The poll hands the page the point a
// pointermove would have given, in the page's own pixels -- the zoom is held at 1, so the window's
// coordinates are the page's -- and a page that hears the moves anyway simply gets the same answer
// twice.
const CURSOR_POLL_MS = 40;

// Her voice is a sound, and a browser will not start one without a press. This window is the hand's own,
// and the page has remembered whether that hand left her voice on: without this, every reload would
// spend the permission again and the row would come back silent. What it does not lift is the
// microphone's own press -- the page still asks for that behind one -- and the rule belongs to this
// window rather than to the server, so the same page opened in a browser is still held to it, and says
// so on the row instead of claiming a silence was chosen.
app.commandLine.appendSwitch('autoplay-policy', 'no-user-gesture-required');

app.whenReady().then(() => {
  const { width, height } = screen.getPrimaryDisplay().workAreaSize;
  const win = new BrowserWindow({
    width: 440, height: 640, x: width - 460, y: height - 660, // until the page sizes it to her reach
    transparent: true, frame: false, hasShadow: false, backgroundColor: '#00000000',
    alwaysOnTop: true, skipTaskbar: false,
    webPreferences: {
      // An occluded window stops drawing, and whether the cursor is on her is read from the frame it
      // drew (zrb_avatar/js/desktop.js `drawn`): with the loop stopped she never takes the mouse, so
      // she cannot be clicked or dragged while the row at her feet still works, because that row is
      // DOM events and needs no frame. Off is a window nobody is watching still drawing her at
      // IDLE_FPS -- the price of taking the mouse again the moment somebody looks.
      backgroundThrottling: false,
      preload: path.join(__dirname, 'preload.js'),
      additionalArguments: [`--face-origin=${origin ?? ''}`], // the origin the preload gives the bridge to
    },
  });
  // The page asks for the size her reach needs from the current camera, and the window grows around
  // its own centre, which is where she is: turning the camera changes how much room her reach needs,
  // and anchoring a corner instead slid her across the screen as the width changed. The ask is
  // clamped to the work area of the display she is on, and she is kept on it — the window may hang
  // past the edges (see EDGE_HOLD and EDGE_HANG_*): no page can make it enormous, and only our own
  // page may ask.
  const fromPage = event => event.sender === win.webContents && ours(event.senderFrame?.url);
  ipcMain.on('resize', (event, w, h) => {
    if (!fromPage(event) || !Number.isInteger(w) || !Number.isInteger(h)) return;
    const area = screen.getDisplayMatching(win.getBounds()).workArea;
    const size = {
      width: Math.min(Math.max(w, MIN_SIZE), area.width),
      height: Math.min(Math.max(h, MIN_SIZE), area.height),
    };
    const b = win.getBounds();
    // Her middle stays where it is. anchorX is handed the point that has to stay on the display —
    // her own middle, which is also the window's — and takes the half width off itself. It used to
    // be handed the window's new left edge instead, and took half a width off that: every resize
    // slid her half a window to the left, so she could be dragged to the right edge and the next
    // camera move (the caption line's width never changes, so the height did the resizing) threw
    // her back. The top is placed, not anchored, so there the middle is what is passed on.
    win.setBounds({
      x: anchorX(Math.round(b.x + b.width / 2), size.width, area),
      y: anchorY(Math.round(b.y + (b.height - size.height) / 2), size.height, area),
      ...size,
    });
  });
  // The page says when the cursor is on her: then the window takes the mouse, else clicks go
  // through to what is behind it (still forwarding moves, so the page hears it come back).
  if (PASS_THROUGH) win.setIgnoreMouseEvents(true, { forward: true });
  ipcMain.on('hover', (event, over) => {
    if (PASS_THROUGH && fromPage(event) && typeof over === 'boolean') win.setIgnoreMouseEvents(!over, { forward: true });
  });
  // The cursor, read here rather than waited for: see CURSOR_POLL_MS. Sent only when the point moves,
  // and null once it leaves the window, so a still cursor costs one message and nothing else.
  let toldCursor = '';
  const tellCursor = () => {
    if (win.isDestroyed() || win.webContents.isDestroyed()) return;
    const at = screen.getCursorScreenPoint(), b = win.getBounds();
    const point = holds(b, at) ? { x: Math.round(at.x - b.x), y: Math.round(at.y - b.y) } : null;
    const key = point ? `${point.x},${point.y}` : '';
    if (key === toldCursor) return;
    toldCursor = key;
    win.webContents.send('cursor', point);
  };
  setInterval(tellCursor, CURSOR_POLL_MS);
  // Dragged by her body: between the page's start and end, the window follows the cursor from
  // where the drag began (the page's own screen coordinates lag behind a moving window), kept on
  // the display it lands on — as an anchor, so the drag reaches the edge and no further. A drag
  // the page never ends stops when the window loses focus.
  let dragging = null;
  const stopDrag = () => { clearInterval(dragging?.timer); dragging = null; };
  ipcMain.on('drag', (event, on) => {
    if (!fromPage(event) || typeof on !== 'boolean') return;
    stopDrag();
    if (!on) return;
    const from = screen.getCursorScreenPoint(), start = win.getBounds();
    dragging = { timer: setInterval(() => {
      if (win.isDestroyed()) return stopDrag();
      const at = screen.getCursorScreenPoint(), b = win.getBounds();
      const to = { ...b, x: start.x + at.x - from.x, y: start.y + at.y - from.y };
      // a smaller display shrinks the window to fit it first, then it is placed on it
      const area = screen.getDisplayMatching(to).workArea;
      const width = Math.min(b.width, area.width), height = Math.min(b.height, area.height);
      win.setBounds({
        x: anchorX(to.x + b.width / 2, width, area),
        y: anchorY(to.y, height, area),
        width, height,
      });
    }, 16) };
  });
  win.on('blur', stopDrag);
  // The arrangement changes under a window that keeps the coordinates it was placed at: unplug the
  // monitor she was carried to, or shrink the display she is on, and those coordinates can name
  // somewhere no screen holds, which takes a relaunch to undo. What has to be on a screen is her
  // own middle -- js/framing.js resizes the window around it and the caption row sits under her
  // feet -- and the window's rectangle is not the same thing: a window pushed up until only its
  // caption row still shows has all of her above the display, which is what "the buttons are there
  // and she is gone" looked like. So nothing moves while her middle is on a screen, and a
  // monitor plugged in, or the dock coming and going, never shifts a window already where it was
  // put. A stranded window goes to the display nearest her middle -- getDisplayNearestPoint takes a
  // point and promises the nearest, where getDisplayMatching is documented for a rect that still
  // intersects something -- shrunk to fit that display first, as a drag does, placed by the same
  // anchors. What counts as a screen is the display's bounds rather than its work area: a dock that
  // showed over her is not the screen going away, and the work area decides only where she may go.
  const replaceIfStranded = () => {
    if (win.isDestroyed()) return;
    const b = win.getBounds();
    const middle = { x: Math.round(b.x + b.width / 2), y: Math.round(b.y + b.height / 2) };
    if (screen.getAllDisplays().some(d => holds(d.bounds, middle))) return;
    const area = screen.getDisplayNearestPoint(middle).workArea;
    const width = Math.min(b.width, area.width), height = Math.min(b.height, area.height);
    win.setBounds({
      x: anchorX(middle.x, width, area),
      y: anchorY(Math.round(b.y + (b.height - height) / 2), height, area),
      width, height,
    });
  };
  screen.on('display-removed', replaceIfStranded);
  screen.on('display-metrics-changed', replaceIfStranded);
  // The window stays on the server we were pointed at: a page that navigates away (a link, a
  // redirect elsewhere) does not take the always-on-top window with it.
  win.webContents.on('will-navigate', (event, to) => { if (!ours(to)) event.preventDefault(); });
  // The page's size asks are in its own pixels; at any page zoom but 100% (Ctrl+scroll, Ctrl+-,
  // remembered per site) they come out the wrong size and she is drawn blurry. The wheel and keys
  // zoom her camera instead (js/framing.js).
  win.webContents.on('did-finish-load', () => { toldCursor = ''; win.webContents.setZoomFactor(1); win.webContents.setVisualZoomLevelLimits(1, 1); });
  win.webContents.on('zoom-changed', () => win.webContents.setZoomFactor(1));
  win.setAlwaysOnTop(true, 'screen-saver'); // above full-screen windows too
  win.setVisibleOnAllWorkspaces(true, { visibleOnFullScreen: true }); // macOS: also over full-screen apps' Spaces
  // face.py may start after the app: keep retrying.
  win.webContents.on('did-fail-load', () => setTimeout(() => win.loadURL(url), 2000));
  win.loadURL(url);
});

// Whether a URL is on the server we were pointed at: the page stays there, and only a page there
// may size the window. The frame's own origin is what is checked, so an iframe of another site
// cannot ask in the page's place.
function ours(url) {
  try { return origin !== null && new URL(url).origin === origin; } catch { return false; }
}

app.on('window-all-closed', () => app.quit());

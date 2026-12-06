// The conversation sheet (#history): renders sanitized markdown turns, keeps scroll position
// when the user is reading earlier messages, and strips remote images into safe links.

const NEAR_THE_END = 48;
const ABSOLUTE = /^(?:[a-z][a-z0-9+.-]*:|\/\/)/i;

export function reachNothingRemote(container) {
  for (const image of container.querySelectorAll('img')) {
    const source = image.getAttribute('src') || '';
    if (source.startsWith('data:')) {
      image.setAttribute('referrerpolicy', 'no-referrer');
    } else if (ABSOLUTE.test(source)) {
      const link = document.createElement('a');
      link.href = source;
      link.rel = 'noopener noreferrer';
      link.textContent = image.getAttribute('alt') || 'a picture, not loaded';
      image.replaceWith(link);
    }
  }
  for (const link of container.querySelectorAll('a')) {
    link.rel = 'noopener noreferrer';
  }
}

export function renderMarkdown(text) {
  const marked = globalThis.marked;
  const purify = globalThis.DOMPurify;
  if (marked && purify) {
    const clean = document.createElement('template');
    clean.innerHTML = purify.sanitize(
      marked.parse(text, { gfm: true, breaks: true, async: false }),
    );
    reachNothingRemote(clean.content);
    return clean.innerHTML;
  }
  const escaped = text.replace(/[&<>]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;' })[c]);
  return `<p>${escaped}</p>`;
}

export function createHistory({ section, handle, log, newer }) {
  let open = false;

  const turnCount = () => log.childElementCount;
  const atTheEnd = () => log.scrollHeight - log.scrollTop - log.clientHeight < NEAR_THE_END;

  function toTheEnd() {
    log.scrollTop = log.scrollHeight;
    newer.hidden = true;
  }

  function turn(role, text) {
    const element = document.createElement('div');
    element.className = `turn ${role === 'user' ? 'you' : 'her'}`;
    const words = document.createElement('div');
    words.className = 'words';
    words.innerHTML = renderMarkdown(text);
    element.append(words);
    return element;
  }

  function paintPill() {
    const turns = turnCount();
    handle.hidden = turns === 0;
    handle.textContent = open ? '⌄ close' : `▲ ${turns} ${turns === 1 ? 'message' : 'messages'}`;
  }

  function show(value) {
    open = value;
    section.classList.toggle('open', open);
    handle.setAttribute('aria-expanded', String(open));
    paintPill();
    if (open) toTheEnd();
  }

  function toggleHistory() {
    show(!open);
  }

  function showHistory(messages) {
    log.replaceChildren();
    messages.forEach(message => log.append(turn(message.role, String(message.text ?? ''))));
    paintPill();
    if (open) toTheEnd();
  }

  function addTurn(message) {
    const wasAtTheEnd = !open || atTheEnd();
    log.append(turn(message.role, String(message.text ?? '')));
    paintPill();
    if (!open) return;
    if (wasAtTheEnd) toTheEnd();
    else newer.hidden = false;
  }

  if (handle && newer && log && section) {
    handle.addEventListener('click', () => show(!open));
    newer.addEventListener('click', toTheEnd);
    log.addEventListener('scroll', () => { if (atTheEnd()) newer.hidden = true; }, { passive: true });
    addEventListener('keydown', e => {
      if (e.key !== 'h' || e.repeat || e.metaKey || e.ctrlKey || e.altKey) return;
      if (document.documentElement.classList.contains('app')) return;
      toggleHistory();
    });
  }

  return { toggleHistory, showHistory, addTurn };
}

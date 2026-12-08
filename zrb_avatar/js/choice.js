// Interactive choice panel (#choice) for answering zrb questions from the page.

export function createChoice({ panel, header, context, question, options, count, onError }) {
  let shownChoice = null;
  let choiceRun = 0;

  function hide() {
    shownChoice = null;
    if (panel) panel.hidden = true;
  }

  function answer(id, choice) {
    if (!shownChoice || shownChoice.id !== id) return;
    const current = shownChoice;
    const run = choiceRun;
    hide(); // before the post, so a second press on a panel that is going answers nothing twice
    fetch('event', { method: 'POST', body: JSON.stringify({ type: 'answer', id, choice }) })
      .then(response => {
        if (!response.ok) throw new Error(`the server said ${response.status}`);
      })
      .catch(error => {
        onError?.(error);
        if (choiceRun === run) show(current);
      });
  }

  function buildButton(current, option) {
    const label = typeof option?.label === 'string' ? option.label : String(option ?? '');
    const description = typeof option?.description === 'string' ? option.description.trim() : '';
    const button = document.createElement('button');
    button.type = 'button';
    button.append(label);
    if (description) {
      const note = document.createElement('span');
      note.className = 'description';
      note.textContent = description;
      button.append(note);
    }
    button.addEventListener('click', () => answer(current.id, label));
    return button;
  }

  function show(msg) {
    if (!panel) return;
    choiceRun += 1;
    if (msg.closed) {
      if (shownChoice?.id === msg.id) hide();
      return;
    }
    const items = Array.isArray(msg.options) ? msg.options : [];
    shownChoice = { ...msg, options: items };
    panel.hidden = false;
    header.textContent = typeof msg.header === 'string' ? msg.header : '';
    // The facts zrb sent with the question, shown above it: without them a panel asks about
    // something the person answering has to scroll back for.
    if (context) context.textContent = typeof msg.context === 'string' ? msg.context.trim() : '';
    question.textContent = typeof msg.question === 'string' ? msg.question : '';
    options.textContent = '';
    items.forEach(option => options.append(buildButton(shownChoice, option)));
    const total = Number(msg.total);
    count.textContent = total > 1 ? `${Number(msg.index) || 1} of ${total}` : '';
  }

  return { show, hide };
}

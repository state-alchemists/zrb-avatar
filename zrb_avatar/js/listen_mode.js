// What the talk button says and does, from how zrb listens (`mode`) and what the page's own
// microphone is doing. Pure, so every mode can be checked without a browser.
//
// * `hands_free` — the page listens on its own whenever zrb reads the microphone. The button is not
//   a switch then; it only asks for the one tap a browser wants before it lets a page start a
//   microphone it did not start in a press (`needsTap`), or retries one that was refused.
// * `ptt` — a tap sends zrb its recording command (`talk`) and opens the microphone in the same
//   press; a second tap closes it, and the silence that ends the request ends zrb's recording. A
//   recording already running (started from the terminal, or another page) is joined rather than
//   commanded: the command toggles, so sending it again would end that recording instead.
// * `off` — zrb has no dictation, so there is nothing to talk to.
// * `''` — a zrb too old to say: the button is the switch it always was, live while zrb reads.

export const HANDS_FREE = 'hands_free';
export const PUSH_TO_TALK = 'ptt';
export const LISTEN_OFF = 'off';

// How long a tap waits for zrb to start reading before the microphone is closed again: a command
// zrb refused (a recording already running elsewhere) must not leave a page capturing into nothing.
export const TALK_START_SECONDS = 5;

// How long after the page stops sending a recording it started zrb may still be reading before the
// page sends the command again to end it. Closing the microphone sends `CLOSING` (1.5 s) of silence,
// which ends a recording that heard speech at zrb's default pause (1.0 s); a recording that heard
// nothing, or a longer `LLM_DICTATION_SILENCE`, never sees that pause. The command toggles, so it is
// sent only once this has passed with zrb still reading: sooner, it could race the silence's own end
// and start a new recording instead of stopping the old one.
export const TALK_STOP_SECONDS = 2.5;

// `reach` is what the server says ({ remote, listening, name, mode, talk }); `own` is the page's
// microphone ({ mic, starting, needsTap, error }). Returns { disabled, label }.
export function describeTalkButton(reach, own) {
  const who = reach.name || 'zrb';
  const micError = own.error?.startsWith('microphone') ? own.error : '';
  const mode = effectiveMode(reach);
  if (mode === HANDS_FREE) {
    if (own.mic) return { disabled: true, label: 'listening…' };
    if (own.starting) return { disabled: true, label: 'starting…' };
    if (micError) return { disabled: false, label: 'refused · tap to retry' };
    if (own.needsTap) return { disabled: false, label: 'tap to start listening' };
    if (!reach.listening) return { disabled: true, label: `${who} isn't listening` };
    return { disabled: true, label: 'starting…' };
  }
  if (mode === PUSH_TO_TALK) {
    if (micError) return { disabled: false, label: 'refused' };
    if (own.mic) return { disabled: false, label: 'listening…' };
    if (own.starting) return { disabled: false, label: 'starting…' };
    return { disabled: false, label: 'tap to talk' };
  }
  if (mode === LISTEN_OFF) return { disabled: true, label: 'voice off' };
  return {
    disabled: !reach.listening,
    label: micError ? 'refused'
      : own.mic ? 'listening…'
      : own.starting ? 'starting…'
      : reach.listening ? 'tap to talk'
      : reach.remote ? `${who} isn't listening` : `${who} can't hear you`,
  };
}

// Whether the page should open its microphone now, unasked: hands-free, zrb reading, and nothing
// that a tap is waiting to clear.
export function shouldListenOnItsOwn(reach, own) {
  return effectiveMode(reach) === HANDS_FREE && !!reach.listening
    && !own.mic && !own.starting && !own.needsTap && !own.error?.startsWith('microphone');
}

// What a tap on the button does: 'start' (open the microphone), 'talk' (send `reach.talk` and open
// it), 'stop' (close it) or 'none'. A refused microphone is 'start' again: the tap is the retry.
export function talkAction(reach, own) {
  const mode = effectiveMode(reach);
  if (mode === HANDS_FREE) return own.mic || own.starting ? 'none' : 'start';
  if (mode === PUSH_TO_TALK) {
    if (own.mic || own.starting) return 'stop';
    return reach.listening ? 'start' : 'talk';
  }
  if (mode === LISTEN_OFF) return 'none';
  return own.mic || own.starting ? 'stop' : 'start';
}

// Push-to-talk needs a command to send; without one the page falls back to the plain switch.
function effectiveMode(reach) {
  if (reach.mode === PUSH_TO_TALK && !reach.talk) return '';
  return reach.mode || '';
}

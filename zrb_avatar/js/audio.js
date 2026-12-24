// The page's ears and mouth: the microphone in this browser on its way to zrb, and her voice out of
// the speaker beside it. One format up — 16 kHz mono 16-bit, refused at any other — and one stream
// down, at whatever rate she happened to be made at. Her voice is one page's at a time: the page
// whose voice button was pressed holds it (`press`), and the pages that are not that one are told
// so (`speakerIs`) and stop asking.
import {
  AHEAD,
  BLOCK,
  CLOSING,
  HEADERS,
  LATE,
  RATE,
  RETRY,
  RING,
  TARGET,
  captureWorkletUrl,
  contextAt,
  playWorkletUrl,
  samples,
  streamsBody,
  wait,
} from './audio_worklets.js';

// `onState({mic, starting, ears, elsewhere, blocked, error})` on every change of either switch and on
// every refusal, so a page can show what happened without asking; it may be left out. `page` is this
// page's own name: her voice is one page's at a time, so both the press and the stream say whose.
// Callers hold what they return: startMic and stopMic, startEars and stopEars, or both with stop().
export function createAudio({ onState, page = '' } = {}) {
  let listening = false, hearing = false, elsewhere = false, error = '';
  // "Another page has her voice", said by the server; it stays until a press here claims her.
  // The speaker's graph exists and the switch is on, but the browser has not let it run: a context made
  // outside a press answers `resume()` and stays suspended, silently, until a real gesture. The page has
  // to be able to say which of those two it is holding -- a graph made again after a wake lands here
  // on a browser with no press to spare -- so the state is watched rather than assumed.
  let blocked = false;
  // Where the microphone's blocks go and what ends them, set with the request and cleared with it,
  // so a block can never be captured into a request that has stopped.
  let postPcm = null, endPost = null, postFinal = null;
  let micStream = null, micContext = null, micNode = null;
  // A start that is on its way, and which one is newest. Two presses of `m` inside one getUserMedia
  // would otherwise both open a graph, and the second would overwrite the first's fields -- so
  // stopping released one microphone and the other went on capturing.
  let micStarting = false, micGeneration = 0;
  // A start the browser would not run: a microphone opened outside a press gets a context that stays
  // suspended until a real gesture, and captures nothing meanwhile. Said rather than left silent, so
  // a page that listens on its own can ask for the one tap.
  let needsTap = false;
  let earsContext = null, earsNode = null, earsAbort = null;
  // The same for the speaker: a graph being opened is not a graph that will still be wanted when
  // the module it loads answers. Stopping says which start is current, and a start that wakes up
  // out of date builds nothing -- there is no node nobody holds, and so none to leave open.
  let earsGeneration = 0;

  // `starting` is said as well as `mic`, because the two are a second or so apart on a phone: the
  // browser is asked, the graph is made and its worklet is loaded before a word can be captured, and
  // a press with nothing to show for that wait reads as a button that did not take the press. It is
  // the same reason a release before the wait ends cancels it (see the talk button): the press is the
  // whole of the microphone's life here, so it has to look alive from the first moment of it.
  const changed = () => onState?.({
    mic: listening, starting: micStarting, needsTap, ears: hearing, elsewhere, blocked, error,
  });
  // Said out loud rather than swallowed: a microphone the browser refused has to look like a
  // refusal, not like a switch that does nothing. Only when it is something new, since a reader
  // retrying once a second would otherwise say it once a second.
  function failed(reason) {
    if (reason === error) return;
    error = reason;
    changed();
  }

  // The request that carries the microphone. Ending it is stopping: the server answers 204 and keeps
  // what arrived, so 'off' is a closed request rather than a stream of silence for somebody
  // downstream to notice.
  function openPost() {
    if (!streamsBody()) return postEachBlock();
    let open = true;
    postFinal = null; // the closing block goes into this request like any other block
    const body = new ReadableStream({
      start(controller) {
        // A request that went away under the microphone — a server that answered early, a
        // connection that dropped — cannot be written to any more, and a block every tenth of a
        // second at a closed door is a page full of errors. Off is the truth by then, so it is the
        // microphone that stops.
        postPcm = pcm => {
          if (!open) return;
          try {
            controller.enqueue(pcm);
          } catch {
            open = false;
            stopMic();
            failed('microphone: the request closed');
          }
        };
        endPost = () => {
          if (!open) return;
          open = false;
          controller.close();
        };
      },
    });
    // Not awaited: it answers as the body ends, which is after the microphone is already off. A
    // request that never opened at all is a different thing — a proxy in the way, or a browser that
    // refuses a body it has no length for — and it is not a microphone to give up on, so the same
    // audio goes a block at a time instead.
    fetch('/audio', { method: 'POST', body, duplex: 'half', headers: HEADERS })
      .then(res => { if (!res.ok) failed(`microphone refused: ${res.status}`); })
      .catch(() => {
        if (!open) return; // the ending, not the start
        open = false;
        if (listening) postEachBlock();
      });
  }

  // A block at a time, one after another because the order is the audio. A block that cannot leave
  // while two others are on their way is audio from before now and is dropped. This is the fallback
  // for a browser that will not stream a body, and what a stream that failed to open falls back to.
  function postEachBlock() {
    let open = true, sent = 0, chain = Promise.resolve();
    postPcm = pcm => {
      if (!open || sent >= AHEAD) return;
      sent++;
      chain = chain
        .then(() => fetch('/audio', { method: 'POST', body: pcm, headers: HEADERS }))
        .then(res => { if (!res.ok) failed(`microphone refused: ${res.status}`); })
        .catch(() => {})
        .finally(() => { sent--; });
    };
    // The closing silence is not speech, and it is not dropped for arriving behind speech: it is the end of
    // the utterance, with nothing after it to keep alive. Queued on the same chain, so it still arrives
    // last, and past the bound above -- which exists to let old speech go, not the goodbye. Without this a
    // release with two posts still in flight said nothing, and the utterance ran to its half-minute timeout
    // (the review of PR #34, 2026-11-28).
    postFinal = pcm => {
      if (!open) return chain;
      open = false;
      chain = chain
        .then(() => fetch('/audio', { method: 'POST', body: pcm, headers: HEADERS }))
        .then(res => { if (!res.ok) failed(`microphone refused: ${res.status}`); })
        .catch(() => {});
      return chain;
    };
    endPost = () => { open = false; };
  }

  // Whatever happened, in this order: the microphone really off, then the request ended. Reversed, a
  // block could still arrive at a controller that had closed, and 'off' has to mean nothing is
  // captured.
  // `closing` false leaves out the closing silence: a caller that ends zrb's recording by command
  // itself (a page going away) must not also end it by a pause, or the two race a toggle.
  function releaseMic(closing = true) {
    // A graph that was running, as against a start that failed before it made one: only the first has
    // speech behind it to close.
    const wasListening = !!micNode && closing;
    micNode?.port.close();
    micStream?.getTracks().forEach(track => track.stop());
    micContext?.close().catch(() => {});
    micNode = micContext = micStream = null;
    // The release, said in the one language the cutter understands (see CLOSING): 16-bit mono, so two
    // bytes a sample, and every one of them zero. Its own path where the blocks go one at a time, because
    // that path drops a block to stay current and this one is the end rather than news.
    if (wasListening) (postFinal ?? postPcm)?.(new Uint8Array(Math.round(RATE * CLOSING) * 2));
    endPost?.();
    postPcm = endPost = postFinal = null;
  }

  async function startMic() {
    if (listening || micStarting) return;
    // Not a refusal by the user but by the page's origin, and it says so in its own words: a phone on
    // plain http is the usual case, and "cannot read properties of undefined" is not an answer.
    if (!navigator.mediaDevices?.getUserMedia) return failed('microphone: needs https on anything but this machine');
    error = '';
    const generation = ++micGeneration;
    micStarting = true;
    changed(); // before the first await: the press is answered now, not when the browser has finished
    // What this start opened, closed by this start alone: the fields above may by then hold a later
    // press's microphone, and stopping that one is not cleanup.
    let stream = null, context = null;
    const release = () => {
      stream?.getTracks().forEach(track => track.stop());
      context?.close().catch(() => {});
    };
    const superseded = () => generation !== micGeneration;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, channelCount: 1, sampleRate: RATE } });
      if (superseded()) return release(); // a press took over while the browser was asking
      context = await contextAt(RATE);
      if (superseded()) return release();
      if (context.state !== 'running') {
        needsTap = true;
        release();
        return;
      }
      await context.audioWorklet.addModule(captureWorkletUrl());
      if (superseded()) return release();
      // Before the graph runs: the blocks it starts sending need somewhere to go.
      openPost();
      const node = new AudioWorkletNode(context, 'zrb-capture', {
        processorOptions: { step: context.sampleRate / RATE, block: Math.round(RATE * BLOCK) },
      });
      const mute = context.createGain();
      mute.gain.value = 0; // the microphone is not played out loud here; the node needs a sink to be pulled
      node.port.onmessage = ({ data }) => postPcm?.(data);
      context.createMediaStreamSource(stream).connect(node);
      node.connect(mute).connect(context.destination);
      micStream = stream;
      micContext = context;
      micNode = node;
      listening = true;
      needsTap = false;
    } catch (e) {
      failed(`microphone: ${e.message || 'did not start'}`);
      release(); // part of it may have opened before the refusal
      if (!superseded()) releaseMic(); // and the request with it, unless a later press owns that now
    } finally {
      if (!superseded()) micStarting = false;
      changed();
    }
  }

  // Ending the request, not muting it: nothing is captured after this returns. A start still on its
  // way is cancelled rather than raced -- it stops whatever it opened when it notices it is stale.
  function stopMic({ closing = true } = {}) {
    if (!listening && !micStarting) return;
    micGeneration++;
    micStarting = false;
    listening = false;
    releaseMic(closing);
    changed();
  }

  function toggleMic() {
    return listening || micStarting ? stopMic() : startMic();
  }

  // The speaker's graph, made now rather than when the first sentence comes back. A browser gives a
  // page one gesture to start a context in and leaves a context made after it suspended -- silently,
  // with a resolved promise -- so this runs while the key event is still being handled, before the
  // first await and before the first fetch. No `sampleRate` is asked for: a constructor that cannot
  // honour a rate throws, and inside a keypress there is no second chance to make a graph, while the
  // sentence's own rate is already the `step` the worklet reads its ring at (see PLAY and ears).
  // A context the browser will not run is not a page that is listening, so it goes off and says so.
  function contextNow() {
    const context = new AudioContext();
    context.onstatechange = () => noteBlocked(context);
    context.resume()
      .then(() => noteBlocked(context))
      .catch(e => {
        if (earsContext !== context) return; // stopped, or replaced: not this graph's business
        stopEars();
        failed(`speaker: ${e.message || 'did not start'}`);
      });
    return context;
  }

  // Whether the browser is holding this graph rather than running it. Read after `resume()` and on every
  // state change, because that is when the answer moves: a graph made inside a press runs from its first
  // tick, one made outside a press answers the promise and stays suspended, and the press that frees it
  // is the same page's next gesture.
  function noteBlocked(context) {
    if (earsContext !== context) return; // stopped, or replaced: not this graph's business
    const now = context.state !== 'running';
    if (now === blocked) return;
    blocked = now;
    changed();
  }

  // The speaker's node, made on that graph once the first sentence has said what rate it was made
  // at: `step` is that rate against this graph's, so 22 kHz speech plays at 22 kHz on a 48 kHz graph
  // -- the resampling happens in the worklet, which is why the graph is the browser's own and a
  // second one is never made late. A later sentence at another rate only moves the step, so a rate
  // change is not a click; the stream itself ends when one happens (see hear) and is asked for again.
  async function ears(rate, generation) {
    if (earsNode) {
      earsNode.port.postMessage({ step: rate / earsContext.sampleRate });
      return earsNode;
    }
    const context = earsContext;
    if (!context) return null; // stopped before the module was asked for: nothing to play into
    await context.audioWorklet.addModule(playWorkletUrl());
    // Stopping is not something a pending load can undo. The graph above is that press's, and
    // stopEars has closed it and cleared the field by now, so a node made here would be one nobody
    // owns: never closed, still holding this device's audio session, and still fed the next
    // sentence. Out of date, the answer is no node at all.
    if (generation !== earsGeneration) return null;
    const node = new AudioWorkletNode(context, 'zrb-play', {
      processorOptions: {
        step: rate / context.sampleRate,
        target: Math.round(context.sampleRate * TARGET),
        most: Math.round(context.sampleRate * LATE),
        ring: Math.round(context.sampleRate * RING),
      },
    });
    node.connect(context.destination);
    earsNode = node;
    return node;
  }

  // One response, read to its end: a sentence made at a new rate ends it, and the next pass reads the
  // new rate out of the headers rather than playing that one at the old pitch.
  async function hear(res, generation) {
    const rate = Number(res.headers.get('X-Sample-Rate'));
    if (!Number.isFinite(rate) || rate <= 0) throw new Error('no sample rate on the out stream');
    const node = await ears(rate, generation);
    if (!node) return; // the press was taken back while the worklet was loading: nothing to read into
    const reader = res.body.getReader();
    let rest = new Uint8Array(0);
    for (;;) {
      const { value, done } = await reader.read();
      if (done) return;
      if (!value?.length) continue;
      const [pcm, kept] = samples(value, rest);
      rest = kept;
      if (pcm.length) node.port.postMessage({ pcm }, [pcm.buffer]);
    }
  }

  // A press and the release that undoes it are two requests from one page, and the wire promises
  // nothing about their order: a release that overtook its own claim would leave her voice with a
  // page whose ears are already off, and every other page answered 409 until that tab closed. They
  // leave here one behind the other, so the server sees them in the order this page made them.
  // `keepalive` on the release, because the last press may be the last thing this page does.
  let presses = Promise.resolve();
  function press(on) {
    const body = JSON.stringify({ page, on });
    const sent = presses.then(() => fetch('/voice', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body,
      keepalive: !on,
    }));
    presses = sent.catch(() => {}); // one failure does not stop the press after it
    return sent;
  }

  // Her stream, asked for again for as long as the ears are on. A failure is a second's pause and
  // another ask: the server may be restarting, and only stopEars ends this. Nothing here claims --
  // the answer is one long read that ends when her voice moves or her rate changes, and a page that
  // claimed on the way back would take her from the page whose button was just pressed.
  async function pump(signal, generation) {
    const asking = `/audio/out?page=${encodeURIComponent(page)}`;
    while (!signal.aborted) {
      try {
        const res = await fetch(asking, { signal, cache: 'no-store' });
        if (res.status === 409) {
          elsewhere = true; // "voice elsewhere" rather than a mute somebody chose
          stopEars();
          return;
        }
        if (!res.ok || !res.body) {
          failed(`audio out: ${res.status}`);
          await wait(RETRY);
          continue;
        }
        await hear(res, generation);
      } catch (e) {
        if (signal.aborted) return;
        failed(`audio out: ${e.message || 'stopped'}`);
        await wait(RETRY);
      }
    }
  }

  // The out stream, asked for again without touching the graph: the node keeps what it has already
  // been handed, and the next response carries what comes after it. This is the half a lock breaks
  // and a resume cannot mend -- the response that was open when the screen went need never answer
  // again, and `hear` is still waiting on it, so the page would sit with a working graph and nothing
  // to play. Only the page can end that read, so it ends it here and asks anew.
  function reaskEars() {
    if (!hearing) return;
    earsAbort?.abort();
    earsAbort = new AbortController();
    pump(earsAbort.signal, earsGeneration).catch(() => {});
  }

  // On, inside the press that asked for it: the graph is made here, while the key event is still
  // being handled, and her voice is claimed before the stream is asked for -- the stream is served to
  // the page that holds her and to no other, so asking first would be asking for a 409. A rejection
  // reaches the page's status line through `failed`: a page which cannot play says so rather than
  // sitting there reporting that it is listening.
  function startEars() {
    if (hearing) return rebuildEars(); // a graph the browser is holding is what the press is for
    let context;
    try {
      context = contextNow();
    } catch (e) {
      return failed(`speaker: ${e.message || 'did not start'}`); // no graph at all: said, not swallowed
    }
    hearing = true;
    elsewhere = false; // a press here claims her, which the server confirms by telling every page
    error = '';
    earsContext = context;
    const generation = ++earsGeneration;
    earsAbort = new AbortController();
    const signal = earsAbort.signal;
    changed();
    press(true).then(() => {
      if (!signal.aborted) pump(signal, generation).catch(() => {});
    }, e => {
      if (signal.aborted) return; // the press was taken back while the claim was in flight
      stopEars();
      failed(`voice: ${e.message || 'could not be claimed'}`);
    });
  }

  // Off: her voice is let go, the response -- one long read that only the page can end -- is aborted,
  // and the graph is closed a moment after it, since an idle one still holds this device's audio
  // session. The generation says the graph being closed is the one any pending start was opening.
  function stopEars() {
    if (!hearing) return;
    hearing = false;
    earsGeneration++;
    earsAbort?.abort(); // one long response, and only the page can end it
    earsAbort = null;
    earsNode?.disconnect();
    earsContext?.close().catch(() => {}); // an idle graph still holds this device's audio session
    earsNode = earsContext = null;
    blocked = false; // nothing is left to be held: there is no graph
    press(false).catch(() => {}); // behind any press still on its way, so the newest state stands
    changed();
  }

  // The `speaker` event names the page that holds her voice, or nobody (an empty id). It is a label
  // for a page that is not hearing her -- where her voice went, or that it is nobody's again -- and
  // it never touches a stream that is running. A page that is reading her needs no telling: her
  // stream ends when her voice moves, and the 409 it is answered when it asks again is what stops it.
  // Acting here instead would race the page's own press: a claim still on its way arrives after the
  // event that ran ahead of it, and the release this page sent on the strength of that event would
  // take her from the page whose claim did land (review of #54).
  function speakerIs(owner) {
    if (hearing) return; // its own stream's answer stops it, and says why
    if (!owner) {
      if (!elsewhere) return;
      elsewhere = false;
      changed();
      return;
    }
    if (owner === page) return; // her voice is this page's already: nothing to say about it
    elsewhere = true;
    changed();
  }

  // The graph a browser will not resume is made again with the switch untouched: her voice is still
  // this page's, so nothing is pressed and nothing is let go. A reader that claimed on its way back
  // would take her from the page a hand had moved her to, and a release would give her up on a
  // screen that only dimmed.
  function rebuildEars() {
    if (!hearing) return;
    let context;
    try {
      context = contextNow();
    } catch (e) {
      stopEars();
      return failed(`speaker: ${e.message || 'did not start'}`);
    }
    earsAbort?.abort(); // the stream it was reading ends with the graph it played into
    earsNode?.disconnect();
    earsContext?.close().catch(() => {});
    earsNode = null;
    earsContext = context;
    const generation = ++earsGeneration;
    earsAbort = new AbortController();
    changed();
    pump(earsAbort.signal, generation).catch(() => {});
  }

  // A phone that dims its screen suspends these graphs rather than refusing them: the screen
  // going off is not the user saying no, so neither switch goes off and neither graph may be
  // left for dead. Measured on a phone on 2026-11-28: the page came back holding a microphone
  // nothing was feeding, and zrb went on reading a route that stayed silent until the page was
  // reloaded. The microphone is woken the way a press wakes it -- a track the device took is
  // opened again, and one it left alone is only resumed. Neither direction waits on the other:
  // a microphone that had to be opened again used to take her voice's wake down with it.
  //
  // The speaker is where a resume alone was measured not to be enough: through the installed app on
  // 2026-11-29 the page came back, `resume()` answered without a word, and nothing was heard until
  // her voice was switched off and on again. The graph is not the half that switch repairs --
  // asking for the out stream again is, and that is the one part a page can do for itself, because
  // the response it was reading when the screen went need never answer again. So a return resumes
  // the graph it already has and asks anew: what the node holds is kept, and what comes next
  // arrives. Only a graph the browser will not run at all is rebuilt, since nothing in it is left
  // to protect -- and that rebuild is the one thing here a browser may refuse outside a press, so
  // a graph still not running a second later says so on the line rather than leaving a page that
  // reports a speaker and plays nothing.
  async function wake() {
    if (listening && micContext) {
      // Ended is not the only way a phone takes the microphone: Android leaves the track `live` and
      // mutes it, and a muted track sends the same silence an ended one does. Either way the device
      // has handed it to someone else, and only opening a track again gets audio back out of it.
      const taken = !!micStream && micStream.getTracks().some(
        track => track.readyState !== 'live' || track.muted,
      );
      if (taken) {
        stopMic();
        await startMic();
      } else {
        const context = micContext;
        await context.resume().catch(() => {});
        // And a graph that will not run again is a microphone nobody is reading: the press's own
        // arrangement is a new one, so a return with the switch still on makes one.
        if (micContext === context && context.state !== 'running') {
          stopMic();
          await startMic();
        }
      }
    }
    if (hearing && earsContext) {
      const context = earsContext;
      await context.resume().catch(() => {});
      if (earsContext !== context) return; // a press owns her voice by now: not this return's work
      if (context.state === 'running') return reaskEars(); // alive: what is missing is the stream
      rebuildEars(); // nothing left to keep: a graph made again, and her voice still this page's
      // Said rather than guessed: this is the one path a browser may refuse, and the status line is
      // where that has to show up rather than in a report of "no sound" with nothing behind it. A
      // rebuild that failed outright left no graph at all, which is already on that line.
      const started = earsContext;
      setTimeout(() => {
        if (started && earsContext === started && started.state !== 'running') {
          failed(`speaker: ${started.state} after the screen`);
        }
      }, 1000);
    }
  }
  addEventListener('visibilitychange', () => {
    if (document.visibilityState !== 'visible') return;
    wake().catch(() => {}); // a refusal here is a page as quiet as it already was
  });

  return {
    get listening() { return listening; }, // the microphone is being sent, not merely open
    get hearing() { return hearing; }, // the out stream is being asked for and played
    get blocked() { return blocked; }, // the switch is on and the browser is holding the sound back
    get error() { return error; }, // the last refusal, in words, until the next attempt clears it
    startMic,
    stopMic,
    toggleMic,
    startEars,
    stopEars,
    speakerIs,
    // Both at once, for a page going away: off then means off in both directions.
    stop() {
      stopMic();
      stopEars();
    },
  };
}

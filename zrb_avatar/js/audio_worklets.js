// AudioWorklet processor sources, audio protocol constants, and PCM/stream helpers.

export const CAPTURE = `
class Capture extends AudioWorkletProcessor {
  constructor({ processorOptions }) {
    super();
    this.step = processorOptions.step; // input samples per output sample: 3 for a 48 kHz graph
    this.size = processorOptions.block; // output samples held before one message
    this.pcm = new Int16Array(this.size);
    this.have = 0;
    this.want = 0; // input samples counted into the next output sample
    this.sum = 0;
    this.count = 0;
  }
  process(inputs) {
    const input = inputs[0][0];
    if (!input) return true; // no microphone this block: silence, not a crash
    for (let i = 0; i < input.length; i++) {
      this.sum += input[i];
      this.count++;
      this.want++;
      if (this.want < this.step) continue;
      this.want -= this.step;
      this.push();
    }
    return true;
  }
  push() {
    const mean = Math.max(-1, Math.min(1, this.sum / this.count));
    this.pcm[this.have++] = Math.round(mean * 32767);
    this.sum = 0;
    this.count = 0;
    if (this.have < this.size) return;
    this.port.postMessage(this.pcm.slice());
    this.have = 0;
  }
}
registerProcessor('zrb-capture', Capture);
`;

export const PLAY = `
class Play extends AudioWorkletProcessor {
  constructor({ processorOptions }) {
    super();
    this.step = processorOptions.step;
    this.target = processorOptions.target; // samples held before the first sound
    this.most = processorOptions.most; // samples allowed to wait, past which the oldest goes
    this.ring = new Float32Array(processorOptions.ring);
    this.write = 0; // samples ever written
    this.read = 0; // fractional, so step is not rounded to a whole sample
    this.on = false;
    this.port.onmessage = ({ data }) => {
      if (data.clear) return this.clear();
      if (data.pcm) return this.fill(data.pcm);
      if (data.step) this.step = data.step;
    };
  }
  fill(pcm) {
    const size = this.ring.length;
    if (this.write - this.read > this.most) this.read = this.write - this.most;
    for (let i = Math.max(0, pcm.length - size); i < pcm.length; i++) this.ring[this.write++ % size] = pcm[i] / 32768;
  }
  clear() {
    this.read = this.write;
    this.on = false;
  }
  process(_, outputs) {
    const out = outputs[0][0];
    if (!out) return true;
    const size = this.ring.length;
    if (!this.on && this.write - this.read >= this.target) this.on = true;
    for (let i = 0; i < out.length; i++) {
      if (!this.on) { out[i] = 0; continue; }
      const at = Math.floor(this.read), f = this.read - at;
      const a = this.ring[at % size], next = at + 1;
      out[i] = a + ((next < this.write ? this.ring[next % size] : a) - a) * f;
      this.read += this.step;
      if (this.read < this.write) continue;
      this.read = this.write;
      this.on = false;
    }
    return true;
  }
}
registerProcessor('zrb-play', Play);
`;

export const RATE = 16000;
export const BLOCK = 0.1;
export const TARGET = 0.1;
export const LATE = 0.5;
export const CLOSING = 1.5;
export const RING = 4;
export const RETRY = 1000;
export const AHEAD = 2;

export const HEADERS = {
  'Content-Type': 'application/octet-stream',
  'X-Sample-Rate': String(RATE),
  'X-Channels': '1',
};

export const wait = ms => new Promise(done => setTimeout(done, ms));

const workletUrl = source => URL.createObjectURL(new Blob([source], { type: 'text/javascript' }));
let captureUrl, playUrl;

export function captureWorkletUrl() {
  return (captureUrl ??= workletUrl(CAPTURE));
}

export function playWorkletUrl() {
  return (playUrl ??= workletUrl(PLAY));
}

// Whether this browser supports streaming POST request bodies (`duplex: "half"`).
export function streamsBody() {
  try {
    return new Request('/audio', { method: 'POST', body: new ReadableStream(), duplex: 'half' }).duplex === 'half';
  } catch {
    return false;
  }
}

// Decode a chunk of 16-bit little-endian PCM samples, keeping any trailing odd byte for the next chunk.
export function samples(bytes, rest) {
  const all = new Uint8Array(rest.length + bytes.length);
  all.set(rest);
  all.set(bytes, rest.length);
  const even = all.length & ~1, view = new DataView(all.buffer, 0, even), pcm = new Int16Array(even >> 1);
  for (let i = 0; i < pcm.length; i++) pcm[i] = view.getInt16(i * 2, true);
  return [pcm, all.subarray(even)];
}

export async function contextAt(rate) {
  let context;
  try {
    context = new AudioContext(rate ? { sampleRate: rate } : undefined);
  } catch {
    context = new AudioContext();
  }
  await context.resume().catch(() => {});
  return context;
}

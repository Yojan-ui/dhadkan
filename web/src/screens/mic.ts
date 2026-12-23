// The microphone, shared by the live recorder (?view=record) and the owner's phone check (/record).
// Browser processing is off (no echo cancellation, noise suppression or auto gain): the phone's own
// microphone is what each machine's normal is learned from, and it must sound the same every time.
import { level, resample, SR } from "./recorderCore";

const SILENT_MS = 4000;
export const MIC_STOPPED = "The microphone stopped sending sound.";

export class Mic {
  ctx: AudioContext | null = null;
  stream: MediaStream | null = null;
  node: ScriptProcessorNode | null = null;
  chunks: Float32Array[] = [];
  onLevel: (bar: number) => void = () => undefined;

  async start() {
    this.stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 },
    });
    this.ctx = new AudioContext();
    void this.ctx.resume().catch(() => undefined); // iPhones may hand it over asleep
    const src = this.ctx.createMediaStreamSource(this.stream);
    // ScriptProcessor is old but works on every phone browser; 4096 samples ~ 85 ms at 48 kHz
    this.node = this.ctx.createScriptProcessor(4096, 1, 1);
    this.node.onaudioprocess = (e) => {
      const x = new Float32Array(e.inputBuffer.getChannelData(0));
      this.chunks.push(x);
      this.onLevel(level(x).bar);
    };
    src.connect(this.node);
    this.node.connect(this.ctx.destination);
  }

  async clip(seconds: number, cancelled: () => boolean): Promise<Float32Array | null> {
    if (!this.ctx) return null;
    this.chunks = [];
    const rate = this.ctx.sampleRate;
    const need = Math.round(seconds * rate);
    let got = 0;
    let quietSince = Date.now();
    for (;;) {
      const now = this.chunks.reduce((n, c) => n + c.length, 0);
      if (now >= need) break;
      if (cancelled()) return null;
      if (now > got) quietSince = Date.now();
      // a call came in, the screen locked, or another app took the microphone: say so instead of waiting for ever
      else if (Date.now() - quietSince > SILENT_MS) throw new Error(MIC_STOPPED);
      got = now;
      await new Promise((r) => setTimeout(r, 100));
    }
    const all = new Float32Array(need);
    let o = 0;
    for (const c of this.chunks) {
      all.set(c.subarray(0, Math.min(c.length, need - o)), o);
      o += c.length;
      if (o >= need) break;
    }
    return to16k(all, rate);
  }

  /** Everything heard since start() (or the last take), at 16 kHz: a recording of any length. */
  async take(): Promise<Float32Array | null> {
    if (!this.ctx || !this.chunks.length) return null;
    const all = new Float32Array(this.chunks.reduce((n, c) => n + c.length, 0));
    let o = 0;
    for (const c of this.chunks) {
      all.set(c, o);
      o += c.length;
    }
    this.chunks = [];
    return to16k(all, this.ctx.sampleRate);
  }

  stop() {
    this.node?.disconnect();
    this.stream?.getTracks().forEach((tr) => tr.stop());
    void this.ctx?.close();
    this.ctx = this.stream = this.node = null;
  }
}

export async function to16k(x: Float32Array, rate: number): Promise<Float32Array> {
  if (rate === SR) return x;
  try {
    const n = Math.floor((x.length * SR) / rate);
    const off = new OfflineAudioContext(1, n, SR);
    const buf = off.createBuffer(1, x.length, rate);
    buf.copyToChannel(new Float32Array(x), 0);
    const s = off.createBufferSource();
    s.buffer = buf;
    s.connect(off.destination);
    s.start();
    return (await off.startRendering()).getChannelData(0).slice();
  } catch {
    return resample(x, rate);
  }
}

/** An uploaded recording (any format the phone's browser can play: m4a, mp3, ogg, wav, webm), mono, 16 kHz. */
export async function decodeAudioFile(file: Blob): Promise<Float32Array> {
  const data = await file.arrayBuffer();
  const ctx = new AudioContext();
  try {
    const buf = await ctx.decodeAudioData(data);
    const mono = new Float32Array(buf.length);
    for (let ch = 0; ch < buf.numberOfChannels; ch++) {
      const x = buf.getChannelData(ch);
      for (let i = 0; i < x.length; i++) mono[i] += x[i] / buf.numberOfChannels;
    }
    return await to16k(mono, buf.sampleRate);
  } finally {
    void ctx.close();
  }
}

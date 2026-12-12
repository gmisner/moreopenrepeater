/** Play 16-bit little-endian mono PCM from the live-audio websocket. */

/**
 * Open at the device rate. Requesting 16 kHz can "succeed" on WebKit while
 * 16 kHz buffers still play silent; `pcm16ToAudioBuffer` resamples instead.
 */
export function openListenAudioContext(_streamRate = 16000): AudioContext {
  return new AudioContext();
}

/** Build an AudioBuffer at the context rate so Safari/WebKit actually auditions the clip. */
export function pcm16ToAudioBuffer(ctx: AudioContext, pcm: Int16Array, streamRate: number): AudioBuffer {
  if (pcm.length === 0) {
    return ctx.createBuffer(1, 1, ctx.sampleRate);
  }
  if (ctx.sampleRate === streamRate) {
    const buffer = ctx.createBuffer(1, pcm.length, streamRate);
    const channel = buffer.getChannelData(0);
    for (let i = 0; i < pcm.length; i++) channel[i] = pcm[i] / 32768;
    return buffer;
  }
  const ratio = ctx.sampleRate / streamRate;
  const frames = Math.max(1, Math.round(pcm.length * ratio));
  const buffer = ctx.createBuffer(1, frames, ctx.sampleRate);
  const channel = buffer.getChannelData(0);
  const last = pcm.length - 1;
  for (let i = 0; i < frames; i++) {
    const src = i / ratio;
    const i0 = Math.min(Math.floor(src), last);
    const i1 = Math.min(i0 + 1, last);
    const frac = src - i0;
    channel[i] = (pcm[i0] * (1 - frac) + pcm[i1] * frac) / 32768;
  }
  return buffer;
}

export async function ensureRunning(ctx: AudioContext): Promise<void> {
  if (ctx.state === "suspended") await ctx.resume();
}

/**
 * Start a tiny silent buffer during the click that opens Listen.
 * iOS/Safari often blocks BufferSource playback that starts later from a
 * websocket handler unless the context has already played something in-gesture.
 */
export async function unlockAudioContext(ctx: AudioContext): Promise<void> {
  await ensureRunning(ctx);
  const buffer = ctx.createBuffer(1, 1, ctx.sampleRate);
  const source = ctx.createBufferSource();
  source.buffer = buffer;
  source.connect(ctx.destination);
  source.start(0);
}

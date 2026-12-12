import { describe, expect, it, vi } from "vitest";
import { openListenAudioContext, pcm16ToAudioBuffer, unlockAudioContext } from "./pcmPlayer";

class FakeAudioContext {
  sampleRate: number;
  state = "running";
  constructor(options?: { sampleRate?: number }) {
    this.sampleRate = options?.sampleRate ?? 48000;
  }
  createBuffer(channels: number, length: number, sampleRate: number) {
    expect(channels).toBe(1);
    expect(sampleRate).toBe(this.sampleRate);
    const data = new Float32Array(length);
    return {
      length,
      sampleRate,
      duration: length / sampleRate,
      getChannelData: () => data,
    };
  }
  createBufferSource() {
    return {
      buffer: null as AudioBuffer | null,
      connect: vi.fn(),
      start: vi.fn(),
    };
  }
  resume = vi.fn().mockResolvedValue(undefined);
}

describe("pcmPlayer", () => {
  it("opens a context at the browser's native rate", () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    const ctx = openListenAudioContext(16000);
    expect(ctx.sampleRate).toBe(48000);
  });

  it("copies PCM when the context already matches the stream rate", () => {
    vi.stubGlobal(
      "AudioContext",
      class extends FakeAudioContext {
        constructor() {
          super({ sampleRate: 16000 });
        }
      },
    );
    const ctx = openListenAudioContext(16000);
    const pcm = Int16Array.from([0, 16384, -16384, 32767]);
    const buffer = pcm16ToAudioBuffer(ctx, pcm, 16000);
    expect(buffer.length).toBe(4);
    const channel = buffer.getChannelData(0);
    expect(channel[1]).toBeCloseTo(0.5, 3);
    expect(channel[2]).toBeCloseTo(-0.5, 3);
  });

  it("resamples when the browser forces a different context rate", () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    const ctx = openListenAudioContext(16000);
    expect(ctx.sampleRate).toBe(48000);
    const pcm = Int16Array.from([0, 32767]);
    const buffer = pcm16ToAudioBuffer(ctx, pcm, 16000);
    // 2 samples at 16 kHz → 6 samples at 48 kHz
    expect(buffer.length).toBe(6);
    expect(buffer.getChannelData(0)[0]).toBeCloseTo(0, 3);
  });

  it("unlocks by starting a silent buffer after resume", async () => {
    vi.stubGlobal("AudioContext", FakeAudioContext);
    const ctx = openListenAudioContext();
    const start = vi.fn();
    const connect = vi.fn();
    vi.spyOn(ctx, "createBufferSource").mockReturnValue({
      buffer: null,
      connect,
      start,
    } as unknown as AudioBufferSourceNode);
    await unlockAudioContext(ctx);
    expect(start).toHaveBeenCalledWith(0);
    expect(connect).toHaveBeenCalled();
  });
});


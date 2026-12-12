/**
 * App-scoped public Listen session (`/ws/public/audio`).
 *
 * Lives above the `/listen` vs dashboard split so phone tab / dashboard
 * navigation does not tear down the websocket or AudioContext.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ensureRunning, openListenAudioContext, pcm16ToAudioBuffer, unlockAudioContext } from "./pcmPlayer";

const LEAD_SECONDS = 0.25;
const MAX_LAG_SECONDS = 1.0;

type PublicListenValue = {
  listening: boolean;
  note: string;
  start: () => Promise<void>;
  stop: () => void;
};

const PublicListenContext = createContext<PublicListenValue | null>(null);

export function PublicListenProvider({ children }: { children: ReactNode }) {
  const [listening, setListening] = useState(false);
  const [note, setNote] = useState("");
  const contextRef = useRef<AudioContext | null>(null);
  const socketRef = useRef<WebSocket | null>(null);
  const nextTimeRef = useRef(0);
  const sampleRateRef = useRef(16000);
  const listeningRef = useRef(false);

  const stop = useCallback(() => {
    socketRef.current?.close();
    socketRef.current = null;
    void contextRef.current?.suspend();
    listeningRef.current = false;
    setListening(false);
    setNote("");
  }, []);

  const start = useCallback(async () => {
    if (listeningRef.current && socketRef.current) return;
    try {
      contextRef.current ??= openListenAudioContext(sampleRateRef.current);
      // Must play something in this click; later websocket frames are not a user gesture on iOS.
      await unlockAudioContext(contextRef.current);
    } catch (error) {
      setNote(error instanceof Error ? error.message : String(error));
      return;
    }
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${protocol}//${location.host}/ws/public/audio`);
    ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      // Quiet repeaters send no frames until something is on the air — don't leave "Connecting…".
      setNote("Connected. You'll hear audio when the repeater transmits.");
    };
    ws.onerror = () => {
      setNote("Couldn't open the audio stream.");
    };
    ws.onmessage = (event) => {
      void (async () => {
        if (typeof event.data === "string") {
          sampleRateRef.current = JSON.parse(event.data).sample_rate;
          setNote("Connected. You'll hear audio when the repeater transmits.");
          return;
        }
        const ctx = contextRef.current;
        if (!ctx) return;
        try {
          await ensureRunning(ctx);
          const ints = new Int16Array(event.data as ArrayBuffer);
          const buffer = pcm16ToAudioBuffer(ctx, ints, sampleRateRef.current);
          const node = ctx.createBufferSource();
          node.buffer = buffer;
          node.connect(ctx.destination);
          const now = ctx.currentTime;
          if (nextTimeRef.current < now + 0.02 || nextTimeRef.current > now + MAX_LAG_SECONDS) {
            nextTimeRef.current = now + LEAD_SECONDS;
          }
          node.start(nextTimeRef.current);
          nextTimeRef.current += buffer.duration;
          setNote("Listening to on-air audio.");
        } catch (error) {
          setNote(error instanceof Error ? error.message : String(error));
        }
      })();
    };
    ws.onclose = () => {
      if (socketRef.current === ws) stop();
    };
    socketRef.current = ws;
    nextTimeRef.current = 0;
    listeningRef.current = true;
    setListening(true);
    setNote("Connecting…");
  }, [stop]);

  // iOS often suspends AudioContext when the page is backgrounded; resume when visible again.
  useEffect(() => {
    const onVis = () => {
      if (document.visibilityState !== "visible" || !listeningRef.current || !contextRef.current) return;
      void ensureRunning(contextRef.current);
    };
    document.addEventListener("visibilitychange", onVis);
    return () => document.removeEventListener("visibilitychange", onVis);
  }, []);

  // Only tear down when the whole app unloads — not when leaving /listen.
  useEffect(() => {
    return () => {
      socketRef.current?.close();
      socketRef.current = null;
      const ctx = contextRef.current;
      contextRef.current = null;
      if (ctx && typeof ctx.close === "function") void ctx.close();
    };
  }, []);

  const value = useMemo(() => ({ listening, note, start, stop }), [listening, note, start, stop]);
  return <PublicListenContext.Provider value={value}>{children}</PublicListenContext.Provider>;
}

export function usePublicListen(): PublicListenValue {
  const value = useContext(PublicListenContext);
  if (!value) throw new Error("usePublicListen needs PublicListenProvider");
  return value;
}

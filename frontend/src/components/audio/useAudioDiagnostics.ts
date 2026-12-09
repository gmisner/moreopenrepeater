import { useEffect, useRef, useState } from "react";
import { api } from "../../api";
import type { AudioDiagnostics } from "./types";

export const DIAGNOSTICS_POLL_MS = 1000;

/** /api/audio/diagnostics about once a second while `active` (its tab is showing). `previous` is the reading before
 * the latest, for showing what changed. */
export function useAudioDiagnostics(active: boolean) {
  const [snapshot, setSnapshot] = useState<AudioDiagnostics | null>(null);
  const [previous, setPrevious] = useState<AudioDiagnostics | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const latest = useRef<AudioDiagnostics | null>(null);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    const tick = async () => {
      try {
        const next = await api<AudioDiagnostics>("/api/audio/diagnostics");
        if (cancelled) return;
        setPrevious(latest.current);
        latest.current = next;
        setSnapshot(next);
        setFailed(null);
      } catch (error) {
        if (!cancelled) setFailed(error instanceof Error ? error.message : String(error));
      }
    };
    void tick();
    const id = window.setInterval(() => {
      if (!document.hidden) void tick();
    }, DIAGNOSTICS_POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [active]);

  return { snapshot, previous, failed };
}

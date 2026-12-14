import type { AudioDiagnostics, LinkKeyup, LinkValues, SoundLevel } from "./types";

export type StageState = "ok" | "warn" | "bad" | "blind" | "unknown";
export type LinkSettingRow = { key: string; label: string; live: string; saved: string; drifted: boolean };
export type LinkPeakSummary = { voice: string; toneOnly: string };
export type Stage = { key: string; title: string; state: StageState; value: string; detail: string };
export type Verdict = { tone: "green" | "yellow" | "red" | "gray"; title: string; detail: string };

/** "7.0 s" for a duration in milliseconds. */
export function seconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} s`;
}

export function peakText(keyup: LinkKeyup): string {
  return keyup.peak_db <= -100 ? "no voice" : `${keyup.peak_db.toFixed(1)} dB`;
}

/** The key-up's start as the radio's own clock reads it, e.g. "15:51 (UTC-5)", for matching a listener's report to
 * a key-up when the radio and the person are in different zones. */
export function radioClock(startedAt: number, utcOffsetMinutes: number): string {
  const shifted = new Date((startedAt + utcOffsetMinutes * 60) * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  const sign = utcOffsetMinutes < 0 ? "-" : "+";
  const abs = Math.abs(utcOffsetMinutes);
  const zone = abs % 60 === 0 ? `${abs / 60}` : `${Math.floor(abs / 60)}:${pad(abs % 60)}`;
  return `${pad(shifted.getUTCHours())}:${pad(shifted.getUTCMinutes())} (UTC${sign}${zone})`;
}

const BLIND: Stage[] = [
  {
    key: "digirig",
    title: "4. Digirig and cable",
    state: "blind",
    value: "Not measurable",
    detail: "Past the sound card, so the software cannot see it.",
  },
  {
    key: "radio",
    title: "5. Radio mic and RF",
    state: "blind",
    value: "Not measurable",
    detail: "A second radio listening nearby can.",
  },
  {
    key: "far",
    title: "6. Distant repeater",
    state: "blind",
    value: "Needs a listener",
    detail: "Someone on the far side has to say what they hear.",
  },
];

/** Where the audio stops on its way from the repeater to the linked radio, from what the software measures.
 * The counters count since the core started (a few at startup is normal), so a stage only warns when one went up
 * since `previous`, the reading before this one. */
export function linkStages(snapshot: AudioDiagnostics, previous: AudioDiagnostics | null = null): Stage[] {
  const link = snapshot.linked_radio;
  const latest = snapshot.link_keyups[0] ?? null;
  const crossing = snapshot.crossing?.repeater_to_link ?? null;
  const before = previous?.crossing?.repeater_to_link ?? null;
  const lateNow = crossing && before ? crossing.overwritten_blocks - before.overwritten_blocks : 0;
  const droppedNow = crossing && before ? crossing.dropped_ms - before.dropped_ms : 0;

  const heard: Stage = !latest
    ? { key: "heard", title: "1. Repeater receive", state: "unknown", value: "No link key-up yet", detail: "Talk on the repeater." }
    : latest.voice_ms > 0
      ? { key: "heard", title: "1. Repeater receive", state: "ok", value: "Voice heard", detail: `peak ${peakText(latest)}` }
      : { key: "heard", title: "1. Repeater receive", state: "warn", value: "No voice offered", detail: "The last key-up had none." };

  const bridge: Stage = !latest
    ? { key: "bridge", title: "2. Bridge", state: "unknown", value: "No link key-up yet", detail: "Nothing has crossed." }
    : latest.voice_ms === 0
      ? { key: "bridge", title: "2. Bridge", state: "warn", value: "No voice crossed", detail: "The last key-up had none." }
      : {
          key: "bridge",
          title: "2. Bridge",
          state: lateNow > 0 || droppedNow > 0 ? "warn" : "ok",
          value: `${seconds(latest.voice_ms)} crossed`,
          detail: crossing
            ? `${crossing.overwritten_blocks} late blocks, ${crossing.dropped_ms.toFixed(0)} ms dropped`
            : "Bridge counters are not available.",
        };

  const glitchTotal = (side: AudioDiagnostics["linked_radio"]) => side.starved_output_blocks + side.output_underflows;
  const glitches = previous ? glitchTotal(link) - glitchTotal(previous.linked_radio) : 0;
  const card: Stage = !link.enabled
    ? { key: "card", title: "3. Link sound card", state: "unknown", value: "Off", detail: "The linked radio is off." }
    : link.error
      ? { key: "card", title: "3. Link sound card", state: "bad", value: "Problem", detail: link.error }
      : !link.running
        ? { key: "card", title: "3. Link sound card", state: "bad", value: "Stopped", detail: "Its audio is not running." }
        : {
            key: "card",
            title: "3. Link sound card",
            state: glitches > 0 ? "warn" : "ok",
            value: "Running",
            detail: `Since the core started: ${link.starved_output_blocks} starved blocks, ${link.output_underflows} underflows`,
          };

  return [heard, bridge, card, ...BLIND];
}

export function linkVerdict(snapshot: AudioDiagnostics): Verdict {
  const link = snapshot.linked_radio;
  const latest = snapshot.link_keyups[0] ?? null;
  if (!link.enabled) {
    return { tone: "gray", title: "The linked radio is off.", detail: "Turn it on in the Linked radio tab to test it." };
  }
  if (link.error || !link.running) {
    return {
      tone: "red",
      title: "The linked radio's audio is not running.",
      detail: link.error ?? "Its sound card did not open. See the Diagnostics tab for drops and restarts.",
    };
  }
  if (!latest) {
    return {
      tone: "gray",
      title: "The link has not keyed yet.",
      detail: "Talk on the repeater for a few seconds. The key-up shows up here as soon as it ends.",
    };
  }
  if (latest.result === "voice") {
    return {
      tone: "green",
      title: "The software sent your voice to the link's sound card.",
      detail: `The last key-up carried ${seconds(latest.voice_ms)} of voice, peak ${peakText(latest)}. If the far end still cannot hear it, the trouble is after the sound card: the Digirig, the cable, the radio's mic input, RF, or the far repeater. Work through the checklist below.`,
    };
  }
  return {
    tone: "yellow",
    title: "The last key-up carried no voice.",
    detail:
      "Only the link's own tone or carrier went out. A short tap on the mic does this, because the carrier stays open for about a second after speech. Talk for a few seconds and look again.",
  };
}

const LINK_SETTING_KEYS = [
  "link_radio_tx_gain_db",
  "link_radio_tx_ctcss_hz",
  "link_radio_tx_ctcss_level_db",
  "link_radio_output_device",
  "link_radio_input_device",
] as const satisfies readonly (keyof LinkValues)[];

const LINK_SETTING_LABELS: Record<(typeof LINK_SETTING_KEYS)[number], string> = {
  link_radio_tx_gain_db: "Transmit gain",
  link_radio_tx_ctcss_hz: "Transmit CTCSS",
  link_radio_tx_ctcss_level_db: "CTCSS level",
  link_radio_output_device: "Transmit sound card",
  link_radio_input_device: "Receive sound card",
};

function formatLinkSetting(key: (typeof LINK_SETTING_KEYS)[number], value: LinkValues[typeof key]): string {
  if (key === "link_radio_tx_ctcss_hz") {
    return value === "" || value == null ? "off" : `${value} Hz`;
  }
  if (key === "link_radio_tx_gain_db" || key === "link_radio_tx_ctcss_level_db") {
    return `${value} dB`;
  }
  const device = String(value || "").trim();
  return device || "System default";
}

/** Link settings that change how voice and tone leave the sound card, with live vs saved for spotting unsaved edits. */
export function linkSettingRows(live: LinkValues, saved: LinkValues): LinkSettingRow[] {
  return LINK_SETTING_KEYS.map((key) => {
    const liveText = formatLinkSetting(key, live[key]);
    const savedText = formatLinkSetting(key, saved[key]);
    return {
      key,
      label: LINK_SETTING_LABELS[key],
      live: liveText,
      saved: savedText,
      drifted: liveText !== savedText,
    };
  });
}

export function linkMixerLevels(levels: SoundLevel[]): SoundLevel[] {
  return levels.filter((level) => level.side === "link_input" || level.side === "link_output");
}

/** The loudest voice block on the last key-up that carried voice, and what the last tone-only key-up measured. */
export function linkPeakSummary(keyups: LinkKeyup[]): LinkPeakSummary {
  const lastVoice = keyups.find((keyup) => keyup.result === "voice");
  const lastToneOnly = keyups.find((keyup) => keyup.result === "no_voice");
  return {
    voice: lastVoice ? peakText(lastVoice) : "no voice key-up yet",
    toneOnly: lastToneOnly
      ? lastToneOnly.peak_db <= -100
        ? "no voice (tone or carrier only)"
        : peakText(lastToneOnly)
      : "no tone-only key-up yet",
  };
}

export const HARDWARE_CHECKS: { key: string; title: string; detail: string }[] = [
  {
    key: "second-radio",
    title: "Second radio test",
    detail:
      "Tune another radio or a scanner to the link's transmit frequency, next to the linked radio, and key through the system. Clear voice there means the radio is fine and the far path is weak. Static there means the audio is not getting into the radio's mic path.",
  },
  {
    key: "hand-key",
    title: "Hand-key test",
    detail: "Key the linked radio by hand and talk into its own mic while the far listener compares.",
  },
  {
    key: "power",
    title: "Power setting",
    detail: "Set the linked radio to high power, if its USB interface does not drop out when it keys.",
  },
  {
    key: "cable",
    title: "Cable and plug",
    detail:
      "Seated fully at both ends, and the plug type the radio accepts for mic audio, not only for PTT.",
  },
];

export function linkReport(
  snapshot: AudioDiagnostics,
  checked: ReadonlySet<string>,
  generated: Date = new Date(snapshot.generated_at * 1000),
  options: { settings?: LinkSettingRow[]; peaks?: LinkPeakSummary; mixerLevels?: SoundLevel[] } = {},
): string {
  const verdict = linkVerdict(snapshot);
  const offset = snapshot.meta.utc_offset_minutes;
  const peaks = options.peaks ?? linkPeakSummary(snapshot.link_keyups);
  const lines = [
    `Link check, ${generated.toISOString()}`,
    verdict.title,
    verdict.detail,
    "",
    `Peaks — last voice key-up: ${peaks.voice}; last tone-only key-up: ${peaks.toneOnly}`,
    "",
    ...linkStages(snapshot).map((s) => `${s.title}: ${s.value} (${s.detail})`),
    "",
  ];
  if (options.settings?.length) {
    lines.push(
      "Link settings (live vs saved):",
      ...options.settings.map((row) =>
        row.drifted ? `${row.label}: live ${row.live}, saved ${row.saved}` : `${row.label}: ${row.live}`,
      ),
      "",
    );
  }
  if (options.mixerLevels?.length) {
    lines.push(
      "Link sound card levels:",
      ...options.mixerLevels.map((level) =>
        `${level.side} ${level.control}: ${level.value}${level.saved ? "" : " (live, not saved in config)"}`,
      ),
      "",
    );
  }
  lines.push(
    `Key-ups, newest first (the radio's clock is UTC${offset < 0 ? "-" : "+"}${Math.abs(offset) / 60}):`,
    ...snapshot.link_keyups.map(
      (k) =>
        `#${k.id} ${radioClock(k.started_at, offset)} keyed ${seconds(k.keyed_ms)}, voice ${seconds(k.voice_ms)}, peak ${peakText(k)}, ${k.result === "voice" ? "voice sent" : "no voice"}${k.in_progress ? " (in progress)" : ""}`,
    ),
    "",
    "Checked by a person:",
    ...HARDWARE_CHECKS.map((c) => `[${checked.has(c.key) ? "x" : " "}] ${c.title}`),
  );
  return lines.join("\n");
}

import type { EngineValues, LinkValues, SoundValues } from "./types";

export const TONE_STYLES = [
  { value: "none", label: "Off" },
  { value: "beep", label: "Beep" },
  { value: "high_low", label: "High–low" },
  { value: "low_high", label: "Low–high" },
  { value: "bee_boo", label: "Bee-boo" },
  { value: "triple", label: "Triple beep" },
  { value: "chirp", label: "Chirp" },
  { value: "bumblebee", label: "Bumblebee" },
  { value: "up_run", label: "Three tones up" },
  { value: "down_run", label: "Three tones down" },
  { value: "bonk", label: "Bonk" },
  { value: "nextel", label: "Nextel chirp" },
  { value: "cw_k", label: 'CW "K"' },
  { value: "cw_r", label: 'CW "R"' },
  { value: "cw_t", label: 'CW "T"' },
  { value: "custom", label: "Custom" },
];

export const TONE_VARIANT_STYLES = [{ value: "same", label: "Same as local users" }, ...TONE_STYLES];

export const SOUND_KEYS = [
  "courtesy_tone_style",
  "courtesy_tone_asset_id",
  "id_asset_id",
  "timeout_tone_asset_id",
  "courtesy_tone_link_style",
  "courtesy_tone_link_asset_id",
  "courtesy_tone_patch_style",
  "courtesy_tone_patch_asset_id",
  "courtesy_tone_custom",
] as (keyof SoundValues)[];

export const SOUND_DEFAULTS: SoundValues = {
  courtesy_tone_style: "beep",
  courtesy_tone_asset_id: "",
  id_asset_id: "",
  timeout_tone_asset_id: "",
  courtesy_tone_link_style: "same",
  courtesy_tone_link_asset_id: "",
  courtesy_tone_patch_style: "same",
  courtesy_tone_patch_asset_id: "",
  courtesy_tone_custom: "880:100 0:40 1320:100",
};

export const ENGINE_KEYS = [
  "audio_enabled",
  "audio_input_device",
  "audio_output_device",
  "radio_model",
  "radio_frequency",
  "radio_notes",
  "rx_deemphasis",
  "tx_preemphasis",
  "cos_source",
  "cos_polarity",
  "cos_gpio_pin",
  "cos_serial_device",
  "cos_serial_line",
  "vox_threshold_db",
  "vox_hold",
  "vox_dtmf_hold",
  "squelch_tail_ms",
  "ptt_output",
  "ptt_gpio_pin",
  "ptt_serial_device",
  "ptt_serial_line",
  "ptt_polarity",
  "tx_delay_ms",
  "tx_gain_db",
  "tx_ctcss_hz",
  "tx_ctcss_level_db",
  "dtmf_mute",
] as (keyof EngineValues)[];

export const ENGINE_DEFAULTS: EngineValues = {
  audio_enabled: false,
  audio_input_device: "",
  audio_output_device: "",
  radio_model: "",
  radio_frequency: "",
  radio_notes: "",
  rx_deemphasis: false,
  tx_preemphasis: false,
  cos_source: "vox",
  cos_polarity: "low",
  cos_gpio_pin: 27,
  cos_serial_device: "",
  cos_serial_line: "cts",
  vox_threshold_db: -40,
  vox_hold: 0.4,
  vox_dtmf_hold: 2,
  squelch_tail_ms: 0,
  ptt_output: "cm108",
  ptt_gpio_pin: 17,
  ptt_serial_device: "",
  ptt_serial_line: "rts",
  ptt_polarity: "high",
  tx_delay_ms: 0,
  tx_gain_db: 0,
  tx_ctcss_hz: "",
  tx_ctcss_level_db: -20,
  dtmf_mute: true,
};

export const LINK_KEYS = [
  "link_radio_enabled",
  "link_radio_mode",
  "link_radio_name",
  "link_radio_model",
  "link_radio_frequency",
  "link_radio_notes",
  "link_radio_input_device",
  "link_radio_output_device",
  "link_radio_cos",
  "link_radio_cos_polarity",
  "link_radio_cos_gpio_pin",
  "link_radio_cos_serial_device",
  "link_radio_cos_serial_line",
  "link_radio_vox_threshold_db",
  "link_radio_ptt",
  "link_radio_ptt_gpio_pin",
  "link_radio_ptt_serial_device",
  "link_radio_ptt_serial_line",
  "link_radio_ptt_polarity",
  "link_radio_tx_gain_db",
  "link_radio_tx_ctcss_hz",
  "link_radio_tx_ctcss_level_db",
  "link_radio_timeout",
  "link_radio_tx_delay_ms",
  "link_radio_squelch_tail_ms",
  "link_radio_courtesy_tone",
  "remote_base_rigctld",
  "remote_base_mhz",
  "remote_base_shift",
  "remote_base_offset_mhz",
  "remote_base_tone_hz",
  "remote_base_rig_mode",
  "remote_base_ranges",
  "remote_base_idle_minutes",
] as (keyof LinkValues)[];

export const LINK_DEFAULTS: LinkValues = {
  link_radio_enabled: false,
  link_radio_mode: "link",
  link_radio_name: "",
  link_radio_model: "",
  link_radio_frequency: "",
  link_radio_notes: "",
  link_radio_input_device: "",
  link_radio_output_device: "",
  link_radio_cos: "vox",
  link_radio_cos_polarity: "low",
  link_radio_cos_gpio_pin: 23,
  link_radio_cos_serial_device: "",
  link_radio_cos_serial_line: "cts",
  link_radio_vox_threshold_db: -40,
  link_radio_ptt: "cm108",
  link_radio_ptt_gpio_pin: 24,
  link_radio_ptt_serial_device: "",
  link_radio_ptt_serial_line: "rts",
  link_radio_ptt_polarity: "high",
  link_radio_tx_gain_db: 0,
  link_radio_tx_ctcss_hz: "",
  link_radio_tx_ctcss_level_db: -20,
  link_radio_timeout: 180,
  link_radio_tx_delay_ms: 0,
  link_radio_squelch_tail_ms: 0,
  link_radio_courtesy_tone: true,
  remote_base_rigctld: "localhost:4532",
  remote_base_mhz: 146.52,
  remote_base_shift: "simplex",
  remote_base_offset_mhz: "",
  remote_base_tone_hz: "",
  remote_base_rig_mode: "FM",
  remote_base_ranges: "144-148, 222-225, 420-450",
  remote_base_idle_minutes: 10,
};

export const CTCSS_TONES = [
  67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5, 107.2, 110.9, 114.8, 118.8, 123.0,
  127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7, 159.8, 162.2, 165.5, 167.9, 171.3, 173.8, 177.3, 179.9, 183.5, 186.2,
  189.9, 192.8, 196.6, 199.5, 203.5, 206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1,
];

export const METER_FLOOR_DB = -80;
export const SILENCE_DB = -120;
/**
 * Default live-meter interval (Balanced). Prefer `POLL_MS_BY` from `prefs`
 * when the operator poll aggressiveness preference is available.
 */
export const POLL_MS = 1000;
/** @deprecated Use silentPollsBeforeHint(pollMs) from prefs — kept for imports. */
export const SILENT_POLLS_BEFORE_HINT = 5;
export const SIDE_LABELS = {
  input: "Receive",
  output: "Transmit",
  link_input: "Link receive",
  link_output: "Link transmit",
} as const;
export const PTT_LABELS: Record<string, string> = { cm108: " · CM108 PTT", gpio: " · GPIO PTT", serial: " · serial PTT" };
export const COS_METHOD_LABELS: Record<string, string> = {
  vox: "Audio level (VOX)",
  ctcss: "CTCSS tone",
  cm108: "CM108 COS",
  gpio: "GPIO",
  serial: "Serial",
};
export const PTT_METHOD_LABELS: Record<string, string> = {
  cm108: "CM108",
  gpio: "GPIO",
  serial: "Serial",
  none: "None (radio VOX)",
};
export const GLITCH_SHORT: Record<string, string> = {
  dropped_input_blocks: "receive drops",
  starved_output_blocks: "transmit gaps",
  input_overflows: "receive overruns",
  output_underflows: "transmit underruns",
};
export const BOARD_NAMES: Record<string, string> = {
  cm108: "Generic CM108/CM119 USB interface",
  "dmk-uri": "DMK URI",
  "digirig-lite": "Digirig Lite",
  "usb-rim-lite": "USB-RIM Lite",
  aioc: "AIOC (All-In-One-Cable)",
  "svxlink-card": "SVXLink Card",
  "svxlink-basic": "SVXLink Basic Board",
  "ics-1x": "ICS Pi Repeater 1X",
  "ics-2x": "ICS Pi Repeater 2X",
};

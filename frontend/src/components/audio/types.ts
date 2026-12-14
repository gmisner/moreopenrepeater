export type Asset = { id: string; kind: string; filename: string; uploaded_at: string };
export type AudioDevice = {
  name: string;
  inputs: number;
  outputs: number;
  default_samplerate: number;
  card?: number | null;
  stable_id?: string | null;
};
export type SerialPort = { path: string; target: string };
export type SoundLevel = {
  side: "input" | "output" | "link_input" | "link_output";
  card: number;
  control: string;
  min: number;
  max: number;
  value: number;
  db: number | null;
  saved: boolean;
  kind?: "volume" | "switch";
};
export type EngineStatus = {
  enabled: boolean;
  running: boolean;
  error: string | null;
  ptt_error?: string | null;
  retry_in_seconds?: number | null;
  sample_rate: number;
  device_sample_rate: number | null;
  rx_level_db: number;
  cos_open: boolean;
  ctcss_hz: number | null;
  transmitting: boolean;
  dropped_input_blocks: number;
  starved_output_blocks: number;
  input_overflows: number;
  output_underflows: number;
  hardware_ptt: string | null;
};

/** Offline WAV / live RX capture score from /api/audio/score and record-score. */
export type AudioScore = {
  duration_seconds: number;
  sample_rate: number;
  peak_dbfs: number;
  rms_dbfs: number;
  median_block_dbfs: number;
  clipping: boolean;
  ctcss_hz: number | null;
  strongest_hz: number | null;
  tone_share: number;
  notes: string[];
};

export type LinkRadioLiveStatus = {
  enabled: boolean;
  running: boolean;
  error: string | null;
  name: string;
  mode: string;
  rx_level_db: number;
  receiving: boolean;
  transmitting: boolean;
  timed_out: boolean;
  rig_error?: string | null;
};

export type GlitchCounter =
  | "dropped_input_blocks"
  | "starved_output_blocks"
  | "input_overflows"
  | "output_underflows";

export type AudioGlitchEvent = {
  at: number;
  last_at: number;
  counter: GlitchCounter;
  count: number;
  state: string;
  transmitting: boolean;
};

type DiagnosticsSide = Record<GlitchCounter, number> & {
  available: boolean;
  enabled: boolean;
  running: boolean;
  error: string | null;
  sample_rate: number | null;
  device_sample_rate: number | null;
  rx_level_db: number;
  transmitting: boolean;
};

export type AudioCrossingDirection = {
  waiting_blocks: number;
  overwritten_blocks: number;
  moved_blocks: number;
  last_moved_seconds_ago: number | null;
  queued_ms: number;
  dropped_ms: number;
  played_ms: number;
};

/** One key-up of the linked radio's transmitter. `voice_ms` counts voice only, not the link's own CTCSS tone. */
export type LinkKeyup = {
  id: number;
  started_at: number;
  keyed_ms: number;
  voice_ms: number;
  peak_db: number;
  in_progress: boolean;
  result: "voice" | "no_voice";
};

/** GET /api/audio/diagnostics: both audio engines side by side. */
export type AudioDiagnostics = {
  version: number;
  generated_at: number;
  repeater: DiagnosticsSide & {
    cos_open: boolean;
    controller_state: string | null;
    retry_in_seconds: number | null;
    lost_for_seconds: number | null;
    stream_restarts: number;
    glitch_events: AudioGlitchEvent[];
  };
  linked_radio: DiagnosticsSide & {
    receiving: boolean;
    stream_restarted_seconds_ago: number | null;
    stream_restarts: number;
    ptt_keyed_count: number;
    ptt_last_keyed_seconds_ago: number | null;
  };
  crossing: { repeater_to_link: AudioCrossingDirection; link_to_repeater: AudioCrossingDirection } | null;
  link_keyups: LinkKeyup[]; // newest first
  usb_timeline: {
    events: UsbDropEvent[];
    kernel_error: string | null;
  };
  meta: { live_audio_enabled: boolean; link_radio_enabled: boolean; hints: string[]; utc_offset_minutes: number };
};

export type UsbDropEvent = {
  at: number;
  seconds_ago: number;
  kind: string;
  source: string;
  detail: string;
  target?: string;
  device?: string;
  reason?: string;
  correlation_id?: string;
  paired_disconnect_seconds_ago?: number;
};

export type SoundValues = {
  courtesy_tone_style: string;
  courtesy_tone_asset_id: string;
  id_asset_id: string;
  timeout_tone_asset_id: string;
  courtesy_tone_link_style: string;
  courtesy_tone_link_asset_id: string;
  courtesy_tone_patch_style: string;
  courtesy_tone_patch_asset_id: string;
  courtesy_tone_custom: string;
};

export type EngineValues = {
  audio_enabled: boolean;
  audio_input_device: string;
  audio_output_device: string;
  radio_model: string;
  radio_frequency: string;
  radio_notes: string;
  rx_deemphasis: boolean;
  tx_preemphasis: boolean;
  cos_source: string;
  cos_polarity: string;
  cos_gpio_pin: number;
  cos_serial_device: string;
  cos_serial_line: string;
  vox_threshold_db: number;
  vox_hold: number;
  vox_dtmf_hold: number;
  squelch_tail_ms: number;
  ptt_output: string;
  ptt_gpio_pin: number;
  ptt_serial_device: string;
  ptt_serial_line: string;
  ptt_polarity: string;
  tx_delay_ms: number;
  tx_gain_db: number;
  tx_ctcss_hz: number | "";
  tx_ctcss_level_db: number;
  dtmf_mute: boolean;
};

export type LinkValues = {
  link_radio_enabled: boolean;
  link_radio_mode: string;
  link_radio_name: string;
  link_radio_model: string;
  link_radio_frequency: string;
  link_radio_notes: string;
  link_radio_input_device: string;
  link_radio_output_device: string;
  link_radio_cos: string;
  link_radio_cos_polarity: string;
  link_radio_cos_gpio_pin: number;
  link_radio_cos_serial_device: string;
  link_radio_cos_serial_line: string;
  link_radio_vox_threshold_db: number;
  link_radio_ptt: string;
  link_radio_ptt_gpio_pin: number;
  link_radio_ptt_serial_device: string;
  link_radio_ptt_serial_line: string;
  link_radio_ptt_polarity: string;
  link_radio_tx_gain_db: number;
  link_radio_tx_ctcss_hz: number | "";
  link_radio_tx_ctcss_level_db: number;
  link_radio_timeout: number;
  link_radio_tx_delay_ms: number;
  link_radio_squelch_tail_ms: number;
  link_radio_courtesy_tone: boolean;
  remote_base_rigctld: string;
  remote_base_mhz: number;
  remote_base_shift: string;
  remote_base_offset_mhz: number | "";
  remote_base_tone_hz: number | "";
  remote_base_rig_mode: string;
  remote_base_ranges: string;
  remote_base_idle_minutes: number;
};

export type ConfigSlice<T> = {
  values: T;
  setField: <K extends keyof T & string>(name: K, value: T[K]) => void;
  dirty: boolean;
  reset: () => void;
  submit: () => Promise<boolean | void>;
  saving: boolean;
};

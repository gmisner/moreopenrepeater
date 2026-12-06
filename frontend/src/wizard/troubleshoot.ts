/** Readings, verdict types and report text for the Digirig troubleshooter wizard. */
import { COS_METHOD_LABELS, PTT_METHOD_LABELS } from "../components/audio/constants";
import type { Config } from "../config";

/** At or below this the input is digital silence (matches src/api/troubleshoot_verdict.py). */
export const DEAD_DB = -90;
const IDLE_NOISE_LOW_DB = -70;
const IDLE_NOISE_HIGH_DB = -50;

export type Side = "local" | "link";
export type StepId = "roles" | "usb" | "idle" | "tx" | "rx" | "verdict";

/** `title` is the heading on the step. `label` is the short name in the Stepper above it. */
export const TROUBLESHOOT_STEPS: { id: StepId; title: string; label: string }[] = [
  { id: "roles", title: "Which radio is which", label: "Roles" },
  { id: "usb", title: "Find each Digirig", label: "USB" },
  { id: "idle", title: "Listen to the idle noise", label: "Idle" },
  { id: "tx", title: "Check each transmitter", label: "TX" },
  { id: "rx", title: "Key up into the radio", label: "RX" },
  { id: "verdict", title: "What to fix", label: "Verdict" },
];

export type SideReadings = {
  running: boolean | null;
  error: string | null;
  idle_rx_db: number | null;
  sample_rms_dbfs: number | null;
  keyed_rx_db: number | null;
  cos_opened: boolean | null;
  peer_tx: boolean | null;
  peer_receiving: boolean | null;
  heard_rf: boolean | null;
};

export type TroubleshootSnapshot = {
  side_under_test: Side;
  link_enabled: boolean;
  roles_confirmed: boolean | null;
  unplugged_role: Side | null;
  vanished_role: Side | "none" | null;
  local: SideReadings;
  link: SideReadings;
};

export type Verdict = {
  verdict: "dead_digirig_rx" | "rx_ok_cos_closed" | "cos_ok_no_peer_tx" | "roles_swapped" | "healthy" | "inconclusive";
  side: Side;
  title: string;
  action: string;
  reasons: string[];
  idle: Record<Side, string>;
};

export type Role = {
  side: Side;
  name: string;
  model: string;
  frequency: string;
  input: string;
  output: string;
  ptt: string;
  cos: string;
  board: string;
};

export type KeyUp = { side: Side; maxLocal: number | null; maxLink: number | null; cos: boolean; peerTx: boolean; peerRx: boolean };

export const SIDE_NAMES: Record<Side, string> = { local: "local radio", link: "linked radio" };

export const IDLE_LABELS: Record<string, { label: string; color: string }> = {
  dead: { label: "Digital silence", color: "red" },
  quiet: { label: "Very quiet", color: "yellow" },
  noise: { label: "Idle noise (normal)", color: "green" },
  hot: { label: "Loud for idle", color: "yellow" },
  unknown: { label: "No reading yet", color: "gray" },
};

export const emptySide = (): SideReadings => ({
  running: null,
  error: null,
  idle_rx_db: null,
  sample_rms_dbfs: null,
  keyed_rx_db: null,
  cos_opened: null,
  peer_tx: null,
  peer_receiving: null,
  heard_rf: null,
});

export function classifyIdle(db: number | null | undefined): keyof typeof IDLE_LABELS {
  if (db == null) return "unknown";
  if (db <= DEAD_DB) return "dead";
  if (db < IDLE_NOISE_LOW_DB) return "quiet";
  if (db <= IDLE_NOISE_HIGH_DB) return "noise";
  return "hot";
}

export function median(values: number[]): number | null {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/** PortAudio names carry `(hw:N,M)`, and N moves when USB re-enumerates. */
export function deviceStem(name: string): string {
  return name.replace(/\s*\(hw:\d+,\d+\)\s*/g, " ").replace(/\s+/g, " ").trim().toLowerCase();
}

/** Which MOR role used a sound card that disappeared when one Digirig was unplugged. */
export function vanishedRoleFor(vanished: string[], roles: Role[]): Side | "none" | null {
  if (!vanished.length) return null;
  const devicesOf = (role: Role) => [role.input, role.output].filter(Boolean);
  const exact = roles.find((role) => devicesOf(role).some((device) => vanished.includes(device)));
  if (exact) return exact.side;
  // Two identical Digirigs share a stem, so a stem match only counts when it points at one role.
  const stems = vanished.map(deviceStem);
  const byStem = roles.filter((role) => devicesOf(role).some((device) => stems.includes(deviceStem(device))));
  return byStem.length === 1 ? byStem[0].side : "none";
}

export function rolesFromConfig(config: Config | null): Role[] {
  const text = (key: string) => (typeof config?.[key] === "string" ? (config[key] as string) : "");
  const roles: Role[] = [
    {
      side: "local",
      name: "Local radio",
      model: text("radio_model"),
      frequency: text("radio_frequency"),
      input: text("audio_input_device"),
      output: text("audio_output_device"),
      ptt: PTT_METHOD_LABELS[text("ptt_output")] ?? text("ptt_output"),
      cos: COS_METHOD_LABELS[text("cos_source")] ?? text("cos_source"),
      board: text("board_preset"),
    },
  ];
  if (config?.link_radio_enabled) {
    roles.push({
      side: "link",
      name: text("link_radio_name") || "Linked radio",
      model: text("link_radio_model"),
      frequency: text("link_radio_frequency"),
      input: text("link_radio_input_device"),
      output: text("link_radio_output_device"),
      ptt: PTT_METHOD_LABELS[text("link_radio_ptt")] ?? text("link_radio_ptt"),
      cos: COS_METHOD_LABELS[text("link_radio_cos")] ?? text("link_radio_cos"),
      board: text("board_preset"),
    });
  }
  return roles;
}

export const fmtDb = (db: number | null | undefined) => (db == null ? "—" : `${db.toFixed(0)} dBFS`);
export const yesNo = (value: boolean | null) => (value == null ? "not checked" : value ? "yes" : "no");

/** Plain text plus JSON, for pasting into a GitHub issue or support chat. */
export function buildReport(args: {
  verdict: Verdict | null;
  snapshot: TroubleshootSnapshot;
  roles: Role[];
  devices: string[];
  vanished: string[];
}): string {
  const { verdict, snapshot, roles, devices, vanished } = args;
  const lines = ["moreopenrepeater link / Digirig troubleshooter"];
  if (verdict) {
    lines.push(`Verdict: ${verdict.verdict} (${SIDE_NAMES[verdict.side]}): ${verdict.title}`);
    lines.push(`Next: ${verdict.action}`);
    for (const reason of verdict.reasons) lines.push(`- ${reason}`);
  } else {
    lines.push("Verdict: not run");
  }
  lines.push("");
  for (const role of roles) {
    lines.push(
      `${role.name}: ${[role.model, role.frequency].filter(Boolean).join(" ") || "no model/frequency set"}; ` +
        `in ${role.input || "system default"}, out ${role.output || "system default"}; PTT ${role.ptt || "—"}; COS ${role.cos || "—"}`,
    );
  }
  lines.push(`Roles confirmed: ${yesNo(snapshot.roles_confirmed)}`);
  if (snapshot.unplugged_role) {
    lines.push(
      `Unplug test: unplugged the ${SIDE_NAMES[snapshot.unplugged_role]}; vanished ${vanished.join(", ") || "nothing"} ` +
        `(MOR role: ${snapshot.vanished_role ?? "unknown"})`,
    );
  }
  for (const side of ["local", "link"] as Side[]) {
    if (side === "link" && !snapshot.link_enabled) continue;
    const r = snapshot[side];
    lines.push(
      `${SIDE_NAMES[side]}: idle ${fmtDb(r.idle_rx_db)} (${classifyIdle(r.idle_rx_db)}), raw sample ${fmtDb(r.sample_rms_dbfs)}, ` +
        `keyed ${fmtDb(r.keyed_rx_db)}, COS opened ${yesNo(r.cos_opened)}, other side TX ${yesNo(r.peer_tx)}, heard RF ${yesNo(r.heard_rf)}` +
        (r.error ? `, error: ${r.error}` : ""),
    );
  }
  lines.push(`Sound devices: ${devices.join("; ") || "none listed"}`);
  lines.push("", "JSON:", JSON.stringify({ verdict, snapshot, roles, devices, vanished }, null, 2));
  return lines.join("\n");
}

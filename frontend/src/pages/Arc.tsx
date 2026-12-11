import {
  Accordion,
  Alert,
  Badge,
  Button,
  Card,
  Group,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  Textarea,
  TextInput,
  Title,
} from "@mantine/core";
import { useMediaQuery } from "@mantine/hooks";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { ActionsHeader } from "../components/ActionsHeader";
import { ConfigActions } from "../components/ConfigActions";
import { EmptyState } from "../components/EmptyState";
import { InfoNote, labeled } from "../components/FieldHint";
import { ErrorCard, LoadingBlock } from "../components/StateCards";
import { notifyError, notifySuccess, useConfigSlice } from "../config";
import { Page } from "../layout/AppShell";

/** Background status refresh — keep light for on-Pi Chromium. */
const REFRESH_MS = 10_000;

type TelemetryReading = {
  name?: string;
  value?: number;
  unit?: string;
};

type LocalMeshTelemetry = {
  battery_level?: number | null;
  voltage?: number | null;
  channel_utilization?: number | null;
  air_util_tx?: number | null;
  uptime_seconds?: number | null;
  latitude?: number | null;
  longitude?: number | null;
  status_text?: string;
  at?: number;
};

type RemoteMeshTelemetry = {
  method?: string;
  status_text?: string;
  latitude?: number | null;
  longitude?: number | null;
  readings?: TelemetryReading[];
  from_site?: string | null;
  at?: number;
};

type ArcMeshtasticStatus = {
  enabled?: boolean;
  phase?: number;
  transport?: string;
  host?: string;
  port?: number;
  serial_port?: string;
  configured?: boolean;
  connected?: boolean;
  hardware_open?: boolean;
  meshtastic_package?: boolean;
  last_telemetry?: LocalMeshTelemetry | null;
  error?: string | null;
  note?: string;
};

type ArcPeerPin = {
  host: string;
  port: number;
  site_id: number;
  static_pubkey: string;
  label: string;
  enabled: boolean;
};

type ArcPeerRow = {
  index?: number;
  key?: string;
  label?: string | null;
  enabled?: boolean;
  primary?: boolean;
  dialable?: boolean;
  configured?: boolean;
  peer_pin_configured?: boolean;
  peer_site_id?: number;
  node_id?: string;
  linked?: boolean;
  keyed?: boolean;
  session_ready?: boolean;
  peer_host?: string;
  peer_port?: number;
  from_site_id?: number;
  audio_attached?: boolean;
  opus_nb?: boolean;
  opus_wb?: boolean;
  tx_codec?: string;
  tx_keyed?: boolean;
  talkgroup_id?: number;
  joined_talkgroup_id?: number;
  noise_pattern?: string;
  local_fingerprint?: string | null;
  peer_pin_fingerprint?: string | null;
  handshake_hash?: string | null;
  telemetry_emitted?: number;
  telemetry_dropped?: number;
  last_remote_telemetry?: RemoteMeshTelemetry | null;
  last_remote_presence?: {
    online?: boolean;
    site_id?: number;
    endpoints?: string[];
    capabilities?: string[];
    from_site?: string | null;
    at?: number;
  } | null;
};

type ArcStatus = {
  enabled: boolean;
  active: boolean;
  site_id: number;
  spike_loopback: boolean;
  peer_host: string;
  peer_port: number;
  listen_port: number;
  noise_initiator: boolean;
  relay_enabled: boolean;
  relay_listen_port: number;
  outbound_relay_host: string;
  outbound_relay_port: number;
  peer_site_id: number;
  via_outbound_relay: boolean;
  tx_codec: string;
  noise_pattern?: string;
  talkgroup_id?: number;
  presence_enabled?: boolean;
  link_state: "down" | "up" | "keyed" | "degraded" | string;
  ready_peers?: number;
  peer_sessions?: number;
  node_id: string;
  started: boolean;
  blocked_reason: string | null;
  site_static_key_set?: boolean;
  peers: ArcPeerRow[];
  transport: Record<string, unknown> | null;
  relay: Record<string, unknown> | null;
  meshtastic?: ArcMeshtasticStatus | null;
  allstar_gateway?: {
    enabled?: boolean;
    phase?: number;
    wired?: boolean;
    wanted?: boolean;
    refused?: string | null;
    running?: boolean;
    error?: string | null;
    arc_keyed?: boolean;
    usrp_keyed?: boolean;
    note?: string;
    ami?: {
      enabled?: boolean;
      attached?: boolean;
      allow_disconnect_all?: boolean;
      last?: { ok?: boolean; action?: string; asl_node?: string; reason?: string | null } | null;
      note?: string;
    };
  } | null;
  dmr_gateway?: {
    enabled?: boolean;
    phase?: number;
    wired?: boolean;
    wanted?: boolean;
    refused?: string | null;
    running?: boolean;
    error?: string | null;
    arc_keyed?: boolean;
    usrp_keyed?: boolean;
    profile?: string;
    link_audio?: string;
    note?: string;
    link?: {
      enabled?: boolean;
      attached?: boolean;
      allow_disconnect_all?: boolean;
      last?: { ok?: boolean; action?: string; target_id?: string; reason?: string | null } | null;
      note?: string;
    };
  } | null;
  echolink_gateway?: {
    enabled?: boolean;
    phase?: number;
    wired?: boolean;
    wanted?: boolean;
    refused?: string | null;
    running?: boolean;
    error?: string | null;
    arc_keyed?: boolean;
    usrp_keyed?: boolean;
    profile?: string;
    link_audio?: string;
    via?: string;
    note?: string;
    link?: {
      enabled?: boolean;
      attached?: boolean;
      allow_disconnect_all?: boolean;
      require_echolink_node?: boolean;
      last?: { ok?: boolean; action?: string; target_id?: string; reason?: string | null } | null;
      note?: string;
    };
  } | null;
};

type ArcValues = {
  arc_enabled: boolean;
  arc_site_id: number;
  arc_spike_loopback: boolean;
  arc_peer_host: string;
  arc_peer_port: number;
  arc_listen_port: number;
  arc_noise_initiator: boolean;
  arc_rx_gain_db: number;
  arc_rx_ceiling: number;
  arc_relay_enabled: boolean;
  arc_relay_listen_port: number;
  arc_outbound_relay_host: string;
  arc_outbound_relay_port: number;
  arc_peer_site_id: number;
  arc_tx_codec: string;
  arc_noise_pattern: string;
  arc_site_static_key: string;
  arc_peer_static_pubkey: string;
  arc_talkgroup_id: number;
  arc_presence_enabled: boolean;
  arc_meshtastic_enabled: boolean;
  arc_meshtastic_transport: string;
  arc_meshtastic_host: string;
  arc_meshtastic_port: number;
  arc_meshtastic_serial_port: string;
  arc_peers: ArcPeerPin[];
  arc_allstar_gateway_enabled: boolean;
  arc_allstar_ami_mirror: boolean;
  arc_allstar_ami_allow_disconnect_all: boolean;
  arc_allstar_lab_usrp_listen: string;
  arc_allstar_lab_usrp_node: string;
  arc_allstar_lab_arc_peer: string;
  arc_dmr_gateway_enabled: boolean;
  arc_dmr_link_mirror: boolean;
  arc_dmr_allow_disconnect_all: boolean;
  arc_dmr_lab_usrp_listen: string;
  arc_dmr_lab_usrp_node: string;
  arc_dmr_lab_arc_peer: string;
  arc_echolink_gateway_enabled: boolean;
  arc_echolink_link_mirror: boolean;
  arc_echolink_allow_disconnect_all: boolean;
  arc_echolink_lab_usrp_listen: string;
  arc_echolink_lab_usrp_node: string;
  arc_echolink_lab_arc_peer: string;
  arc_deny_site_ids: number[];
  arc_deny_pubkey_hashes: string[];
  arc_degraded_loss_ratio: number;
  arc_degraded_jitter_ms: number;
  arc_handshake_rate_limit: number;
  arc_media_rate_limit: number;
  arc_accept_dtmf_from_link: boolean;
};

const emptyPeerPin = (): ArcPeerPin => ({
  host: "",
  port: 0,
  site_id: 0,
  static_pubkey: "",
  label: "",
  enabled: true,
});

const ARC_KEYS = [
  "arc_enabled",
  "arc_site_id",
  "arc_spike_loopback",
  "arc_peer_host",
  "arc_peer_port",
  "arc_listen_port",
  "arc_noise_initiator",
  "arc_rx_gain_db",
  "arc_rx_ceiling",
  "arc_relay_enabled",
  "arc_relay_listen_port",
  "arc_outbound_relay_host",
  "arc_outbound_relay_port",
  "arc_peer_site_id",
  "arc_tx_codec",
  "arc_noise_pattern",
  "arc_site_static_key",
  "arc_peer_static_pubkey",
  "arc_talkgroup_id",
  "arc_presence_enabled",
  "arc_meshtastic_enabled",
  "arc_meshtastic_transport",
  "arc_meshtastic_host",
  "arc_meshtastic_port",
  "arc_meshtastic_serial_port",
  "arc_peers",
  "arc_allstar_gateway_enabled",
  "arc_allstar_ami_mirror",
  "arc_allstar_ami_allow_disconnect_all",
  "arc_allstar_lab_usrp_listen",
  "arc_allstar_lab_usrp_node",
  "arc_allstar_lab_arc_peer",
  "arc_dmr_gateway_enabled",
  "arc_dmr_link_mirror",
  "arc_dmr_allow_disconnect_all",
  "arc_dmr_lab_usrp_listen",
  "arc_dmr_lab_usrp_node",
  "arc_dmr_lab_arc_peer",
  "arc_echolink_gateway_enabled",
  "arc_echolink_link_mirror",
  "arc_echolink_allow_disconnect_all",
  "arc_echolink_lab_usrp_listen",
  "arc_echolink_lab_usrp_node",
  "arc_echolink_lab_arc_peer",
  "arc_deny_site_ids",
  "arc_deny_pubkey_hashes",
  "arc_degraded_loss_ratio",
  "arc_degraded_jitter_ms",
  "arc_handshake_rate_limit",
  "arc_media_rate_limit",
  "arc_accept_dtmf_from_link",
] as (keyof ArcValues)[];

const ARC_DEFAULTS: ArcValues = {
  arc_enabled: false,
  arc_site_id: 0,
  arc_spike_loopback: false,
  arc_peer_host: "",
  arc_peer_port: 0,
  arc_listen_port: 0,
  arc_noise_initiator: true,
  arc_rx_gain_db: 0,
  arc_rx_ceiling: 0.95,
  arc_relay_enabled: false,
  arc_relay_listen_port: 0,
  arc_outbound_relay_host: "",
  arc_outbound_relay_port: 0,
  arc_peer_site_id: 0,
  arc_tx_codec: "opus_nb",
  arc_noise_pattern: "xx",
  arc_site_static_key: "",
  arc_peer_static_pubkey: "",
  arc_talkgroup_id: 0,
  arc_presence_enabled: true,
  arc_meshtastic_enabled: false,
  arc_meshtastic_transport: "tcp",
  arc_meshtastic_host: "",
  arc_meshtastic_port: 4403,
  arc_meshtastic_serial_port: "",
  arc_peers: [],
  arc_allstar_gateway_enabled: false,
  arc_allstar_ami_mirror: false,
  arc_allstar_ami_allow_disconnect_all: false,
  arc_allstar_lab_usrp_listen: "",
  arc_allstar_lab_usrp_node: "",
  arc_allstar_lab_arc_peer: "",
  arc_dmr_gateway_enabled: false,
  arc_dmr_link_mirror: false,
  arc_dmr_allow_disconnect_all: false,
  arc_dmr_lab_usrp_listen: "",
  arc_dmr_lab_usrp_node: "",
  arc_dmr_lab_arc_peer: "",
  arc_echolink_gateway_enabled: false,
  arc_echolink_link_mirror: false,
  arc_echolink_allow_disconnect_all: false,
  arc_echolink_lab_usrp_listen: "",
  arc_echolink_lab_usrp_node: "",
  arc_echolink_lab_arc_peer: "",
  arc_deny_site_ids: [],
  arc_deny_pubkey_hashes: [],
  arc_degraded_loss_ratio: 0.2,
  arc_degraded_jitter_ms: 100,
  arc_handshake_rate_limit: 10,
  arc_media_rate_limit: 75,
  arc_accept_dtmf_from_link: false,
};

const MESH_TRANSPORT_OPTIONS = [
  { value: "tcp", label: "TCP (LAN node, default)" },
  { value: "serial", label: "USB serial" },
];

const NOISE_PATTERN_OPTIONS = [
  { value: "xx", label: "Noise XX (default TOFU)" },
  { value: "ik", label: "Noise IK (requires peer pubkey pin)" },
];

const CODEC_OPTIONS = [
  { value: "opus_nb", label: "Opus narrowband (8 kHz)" },
  { value: "opus_wb", label: "Opus wideband (16 kHz)" },
  { value: "lpcm16_8k", label: "LPCM 16-bit 8 kHz" },
];

const BLOCKED_LABELS: Record<string, string> = {
  disabled: "Arc is switched off in config.",
  gmrs_wireline_forbidden: "GMRS mode refuses Arc voice interconnect. Local repeating is not affected.",
};

function statusSummary(status: ArcStatus): { badge: string; color: string; text: string } {
  if (status.blocked_reason === "gmrs_wireline_forbidden") {
    return {
      badge: "Refused",
      color: "red",
      text: BLOCKED_LABELS.gmrs_wireline_forbidden,
    };
  }
  if (!status.enabled || status.blocked_reason === "disabled") {
    return {
      badge: "Off",
      color: "gray",
      text: "Arc peer linking is switched off. Local repeating is not affected.",
    };
  }
  if (status.link_state === "keyed") {
    return { badge: "Keyed", color: "green", text: "Peer path is up and remote audio is keyed." };
  }
  if (status.link_state === "degraded") {
    return {
      badge: "Degraded",
      color: "amber",
      text: "Peer session is up but loss or jitter is above the path-health thresholds.",
    };
  }
  if (status.link_state === "up") {
    const ready = status.ready_peers ?? 0;
    return {
      badge: ready > 1 ? `${ready} peers` : "Linked",
      color: "green",
      text:
        ready > 1
          ? `${ready} peer sessions are ready.`
          : "Peer session is linked.",
    };
  }
  if (status.started && status.transport) {
    return { badge: "Listening", color: "blue", text: "Arc is started. Waiting for a peer session." };
  }
  if (status.started) {
    return {
      badge: "Started",
      color: "amber",
      text: "Arc is enabled. Set listen port and a peer (or outbound relay) to open a socket.",
    };
  }
  return {
    badge: "Idle",
    color: "gray",
    text: "Arc is enabled but not started yet.",
  };
}

function Stat({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div>
      <dt>
        <Text size="sm" c="dimmed" component="span">
          {labeled(label, hint)}
        </Text>
      </dt>
      <dd style={{ margin: 0 }}>
        <Text fw={600} size="lg" component="span">
          {children}
        </Text>
      </dd>
    </div>
  );
}

function Stats({ children }: { children: React.ReactNode }) {
  return (
    <dl
      style={{
        margin: 0,
        display: "grid",
        gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 14rem), 1fr))",
        gap: "var(--mantine-spacing-md)",
      }}
    >
      {children}
    </dl>
  );
}

function peerLabel(peer: ArcPeerRow): string {
  if (peer.peer_host) {
    return peer.peer_port ? `${peer.peer_host}:${peer.peer_port}` : peer.peer_host;
  }
  return "—";
}

function formatCoord(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toFixed(5);
}

function formatMetric(value: number | null | undefined, unit = ""): string {
  if (value == null || Number.isNaN(value)) return "—";
  const rounded = Number.isInteger(value) ? String(value) : value.toFixed(1);
  return unit ? `${rounded} ${unit}` : rounded;
}

function formatAge(at: number | null | undefined): string {
  if (at == null || !Number.isFinite(at)) return "";
  const age = Math.max(0, Math.floor(Date.now() / 1000 - at));
  if (age < 60) return `${age}s ago`;
  if (age < 3600) return `${Math.floor(age / 60)}m ago`;
  return `${Math.floor(age / 3600)}h ago`;
}

function meshBadge(mesh: ArcMeshtasticStatus | null | undefined): { badge: string; color: string } {
  if (!mesh?.enabled) return { badge: "Off", color: "gray" };
  if (mesh.error) return { badge: "Error", color: "red" };
  if (mesh.connected || mesh.hardware_open) return { badge: "Connected", color: "green" };
  if (mesh.configured) return { badge: "Waiting", color: "blue" };
  return { badge: "Needs host", color: "amber" };
}

type LegacyGatewayStatus = {
  enabled?: boolean;
  refused?: string | null;
  error?: string | null;
  running?: boolean;
  wired?: boolean;
  ami?: { enabled?: boolean; attached?: boolean };
  link?: { enabled?: boolean; attached?: boolean };
};

function gatewayBadge(
  gateway: LegacyGatewayStatus | null | undefined,
): { badge: string; color: string } {
  if (!gateway?.enabled) return { badge: "Off", color: "gray" };
  if (gateway.refused) return { badge: "Refused", color: "red" };
  if (gateway.error) return { badge: "Error", color: "red" };
  if (gateway.running || gateway.wired) return { badge: "Lab running", color: "green" };
  if (gateway.ami?.enabled && gateway.ami.attached) return { badge: "AMI ready", color: "blue" };
  if (gateway.ami?.enabled) return { badge: "AMI on", color: "amber" };
  if (gateway.link?.enabled && gateway.link.attached) return { badge: "Link ready", color: "blue" };
  if (gateway.link?.enabled) return { badge: "Link on", color: "amber" };
  return { badge: "Idle", color: "blue" };
}

export function Arc() {
  const slice = useConfigSlice<ArcValues>(ARC_KEYS, ARC_DEFAULTS);
  const [status, setStatus] = useState<ArcStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);

  const refresh = useCallback(async () => {
    try {
      const next = await api<ArcStatus>("/api/arc");
      if (!alive.current) return;
      setStatus(next);
      setStatusError(null);
    } catch (error) {
      if (!alive.current) return;
      setStatusError(error instanceof Error ? error.message : String(error));
    } finally {
      if (alive.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    alive.current = true;
    void refresh();
    const id = window.setInterval(() => void refresh(), REFRESH_MS);
    return () => {
      alive.current = false;
      window.clearInterval(id);
    };
  }, [refresh]);

  const summary = status ? statusSummary(status) : null;
  const peerRows = status?.peers ?? [];
  const peer = peerRows.find((row) => row.primary) ?? peerRows[0];
  const mesh = status?.meshtastic ?? null;
  const meshSummary = meshBadge(mesh);
  const localMesh = mesh?.last_telemetry ?? null;
  const remoteMesh = peer?.last_remote_telemetry ?? null;
  const meshTransport = slice.values.arc_meshtastic_transport === "serial" ? "serial" : "tcp";
  const keySet = Boolean(status?.site_static_key_set);
  const gateway = status?.allstar_gateway ?? null;
  const dmrGateway = status?.dmr_gateway ?? null;
  const echolinkGateway = status?.echolink_gateway ?? null;
  const gatewaySummary = gatewayBadge(gateway);
  const dmrSummary = gatewayBadge(dmrGateway);
  const echolinkSummary = gatewayBadge(echolinkGateway);
  const showGatewayLive = Boolean(gateway?.enabled);
  const showDmrLive = Boolean(dmrGateway?.enabled);
  const showEcholinkLive = Boolean(echolinkGateway?.enabled);

  const peerPins = useMemo(() => {
    const configured = Array.isArray(slice.values.arc_peers) ? slice.values.arc_peers : [];
    if (configured.length > 0) return configured;
    if (
      slice.values.arc_peer_host ||
      slice.values.arc_peer_port ||
      slice.values.arc_peer_site_id ||
      slice.values.arc_peer_static_pubkey
    ) {
      return [
        {
          host: slice.values.arc_peer_host,
          port: slice.values.arc_peer_port,
          site_id: slice.values.arc_peer_site_id,
          static_pubkey: slice.values.arc_peer_static_pubkey,
          label: "",
          enabled: true,
        },
      ];
    }
    return [];
  }, [
    slice.values.arc_peers,
    slice.values.arc_peer_host,
    slice.values.arc_peer_port,
    slice.values.arc_peer_site_id,
    slice.values.arc_peer_static_pubkey,
  ]);

  const setPeerPins = (next: ArcPeerPin[]) => {
    slice.setField("arc_peers", next);
    const primary =
      next.find((row) => row.enabled && ((row.host && row.port > 0) || row.site_id > 0)) ??
      next.find((row) => row.enabled) ??
      next[0];
    if (primary) {
      slice.setField("arc_peer_host", primary.host);
      slice.setField("arc_peer_port", primary.port);
      slice.setField("arc_peer_site_id", primary.site_id);
      slice.setField("arc_peer_static_pubkey", primary.static_pubkey);
    }
  };

  const showMeshLive = Boolean(mesh?.enabled);
  const narrowPeers = useMediaQuery("(max-width: 53.75em)");

  const updatePeerPin = (index: number, patch: Partial<ArcPeerPin>) => {
    setPeerPins(peerPins.map((peer, i) => (i === index ? { ...peer, ...patch } : peer)));
  };

  return (
    <Page
      title="Arc"
      description="Peer linking over UDP (experimental). Off by default; local repeating never depends on it."
    >
      <Stack gap="lg">
        <Card withBorder padding="lg" radius="md" component="section" aria-label="Arc status">
          <Stack gap="md">
            <Group justify="space-between" align="center" wrap="wrap">
              <Title order={2} className="mor-card-title" style={{ margin: 0 }}>
                Status
              </Title>
              {summary ? (
                <Badge color={summary.color} variant="light" size="lg">
                  {summary.badge}
                </Badge>
              ) : null}
            </Group>
            {loading && !status ? <LoadingBlock label="Loading Arc status" /> : null}
            {statusError && !status ? (
              <ErrorCard title="Could not load Arc status">{statusError}</ErrorCard>
            ) : null}
            {status && summary ? (
              <>
                <Text size="sm">{summary.text}</Text>
                {status.blocked_reason === "gmrs_wireline_forbidden" ? (
                  <Alert color="red" title="Service refuses Arc">
                    Part 95 / GMRS services cannot use peer voice linking. Turn off GMRS mode or leave Arc
                    disabled.
                  </Alert>
                ) : null}
                <Stats>
                  <Stat label="Link" hint="down, up, degraded, or keyed.">
                    {status.link_state}
                  </Stat>
                  <Stat label="Ready peers" hint="How many pinned peers have a live session.">
                    {status.ready_peers ?? 0}
                    {status.peer_sessions != null ? ` / ${status.peer_sessions}` : ""}
                  </Stat>
                  <Stat label="This site" hint="Issued site id and UDP listen port.">
                    {status.site_id || "unset"} · {status.listen_port || "no port"}
                  </Stat>
                  <Stat label="TX codec" hint="Preferred outbound media codec.">
                    {status.tx_codec}
                  </Stat>
                </Stats>
                {peerRows.length > 0 ? (
                  <Table.ScrollContainer minWidth={420}>
                    <Table striped highlightOnHover withTableBorder>
                      <Table.Thead>
                        <Table.Tr>
                          <Table.Th>Peer</Table.Th>
                          <Table.Th>Role</Table.Th>
                          <Table.Th>Session</Table.Th>
                        </Table.Tr>
                      </Table.Thead>
                      <Table.Tbody>
                        {peerRows.map((row, index) => (
                          <Table.Tr key={`${row.peer_host ?? ""}:${row.peer_port ?? 0}:${index}`}>
                            <Table.Td>
                              <Text size="sm" fw={600}>
                                {row.label || peerLabel(row)}
                              </Text>
                              {row.label ? (
                                <Text size="xs" c="dimmed">
                                  {peerLabel(row)}
                                </Text>
                              ) : null}
                            </Table.Td>
                            <Table.Td>
                              <Text size="sm">
                                {row.enabled === false
                                  ? "Off"
                                  : row.primary
                                    ? "Primary"
                                    : row.dialable
                                      ? "Session"
                                      : "Pinned"}
                              </Text>
                            </Table.Td>
                            <Table.Td>
                              <Text size="sm">
                                {row.session_ready
                                  ? row.keyed
                                    ? "Keyed"
                                    : "Ready"
                                  : row.linked
                                    ? "Linked"
                                    : "Idle"}
                              </Text>
                            </Table.Td>
                          </Table.Tr>
                        ))}
                      </Table.Tbody>
                    </Table>
                  </Table.ScrollContainer>
                ) : null}
                <Accordion variant="separated" radius="md">
                  <Accordion.Item value="crypto">
                    <Accordion.Control>Fingerprints &amp; presence</Accordion.Control>
                    <Accordion.Panel>
                      <Stack gap="md">
                        <Stats>
                          <Stat label="Noise" hint="XX is default; IK needs a peer pubkey pin.">
                            {status.noise_pattern || peer?.noise_pattern || "xx"}
                          </Stat>
                          <Stat
                            label="Local fingerprint"
                            hint="SHA-256 of this site's static public key (short)."
                          >
                            {peer?.local_fingerprint ||
                              (typeof status.transport?.local_fingerprint === "string"
                                ? status.transport.local_fingerprint
                                : "—")}
                          </Stat>
                          <Stat label="Peer pin" hint="Configured peer static pubkey fingerprint, if any.">
                            {peer?.peer_pin_fingerprint || "—"}
                          </Stat>
                          <Stat label="Handshake hash" hint="Shared Noise handshake hash after session up.">
                            {peer?.handshake_hash ? `${peer.handshake_hash.slice(0, 16)}…` : "—"}
                          </Stat>
                        </Stats>
                        {peer?.last_remote_presence ? (
                          <Text size="sm" c="dimmed">
                            Presence {peer.last_remote_presence.online ? "online" : "offline"}
                            {peer.last_remote_presence.from_site
                              ? ` · ${peer.last_remote_presence.from_site}`
                              : ""}
                            {peer.last_remote_presence.at
                              ? ` · ${formatAge(peer.last_remote_presence.at)}`
                              : ""}
                          </Text>
                        ) : (
                          <Text size="sm" c="dimmed">
                            No presence announce from a peer yet.
                          </Text>
                        )}
                      </Stack>
                    </Accordion.Panel>
                  </Accordion.Item>
                </Accordion>
              </>
            ) : null}
          </Stack>
        </Card>

        {showMeshLive ? (
          <Card
            withBorder
            padding="lg"
            radius="md"
            component="section"
            aria-label="Meshtastic telemetry"
          >
            <Stack gap="md">
              <Group justify="space-between" align="center" wrap="wrap">
                <Title order={2} className="mor-card-title" style={{ margin: 0 }}>
                  Meshtastic telemetry
                </Title>
                <Badge color={meshSummary.color} variant="light" size="lg">
                  {meshSummary.badge}
                </Badge>
              </Group>
              {mesh?.error ? (
                <Alert color="red" title="Bridge error">
                  {mesh.error}
                </Alert>
              ) : null}
              <Stats>
                <Stat label="Endpoint" hint="Host:port or serial device from config.">
                  {mesh?.transport === "serial"
                    ? mesh.serial_port || "—"
                    : mesh?.host
                      ? `${mesh.host}:${mesh.port ?? 4403}`
                      : "—"}
                </Stat>
                <Stat label="Package" hint="Optional pip extra moreopenrepeater[meshtastic].">
                  {mesh?.meshtastic_package ? "installed" : "missing"}
                </Stat>
                <Stat label="Emitted / dropped" hint="Peer telemetry.report counters for this session.">
                  {peer ? `${peer.telemetry_emitted ?? 0} / ${peer.telemetry_dropped ?? 0}` : "—"}
                </Stat>
              </Stats>
              <Title order={3}>Local node</Title>
              {localMesh ? (
                <>
                  <Stats>
                    <Stat label="Battery">{formatMetric(localMesh.battery_level, "%")}</Stat>
                    <Stat label="Voltage">{formatMetric(localMesh.voltage, "V")}</Stat>
                    <Stat label="Channel util">
                      {formatMetric(localMesh.channel_utilization, "%")}
                    </Stat>
                    <Stat label="Air util TX">{formatMetric(localMesh.air_util_tx, "%")}</Stat>
                    <Stat label="Latitude">{formatCoord(localMesh.latitude)}</Stat>
                    <Stat label="Longitude">{formatCoord(localMesh.longitude)}</Stat>
                  </Stats>
                  <Text size="sm" c="dimmed">
                    {localMesh.status_text || "No status text"}
                    {localMesh.at ? ` · ${formatAge(localMesh.at)}` : ""}
                  </Text>
                </>
              ) : (
                <Text size="sm" c="dimmed">
                  No local mesh reading yet.
                </Text>
              )}
              <Title order={3}>Remote peer</Title>
              {remoteMesh ? (
                <>
                  <Stats>
                    {(remoteMesh.readings ?? []).slice(0, 4).map((reading) => (
                      <Stat key={reading.name || "reading"} label={reading.name || "reading"}>
                        {formatMetric(reading.value, reading.unit || "")}
                      </Stat>
                    ))}
                    <Stat label="Latitude">{formatCoord(remoteMesh.latitude)}</Stat>
                    <Stat label="Longitude">{formatCoord(remoteMesh.longitude)}</Stat>
                  </Stats>
                  <Text size="sm" c="dimmed">
                    {remoteMesh.from_site ? `From ${remoteMesh.from_site}` : "Peer report"}
                    {remoteMesh.status_text ? ` · ${remoteMesh.status_text}` : ""}
                    {remoteMesh.at ? ` · ${formatAge(remoteMesh.at)}` : ""}
                  </Text>
                </>
              ) : (
                <Text size="sm" c="dimmed">
                  No remote telemetry.report received yet.
                </Text>
              )}
            </Stack>
          </Card>
        ) : null}

        {showGatewayLive ? (
          <Card
            withBorder
            padding="lg"
            radius="md"
            component="section"
            aria-label="AllStar gateway"
          >
            <Stack gap="md">
              <Group justify="space-between" align="center" wrap="wrap">
                <Title order={2} className="mor-card-title" style={{ margin: 0 }}>
                  AllStar gateway
                </Title>
                <Badge color={gatewaySummary.color} variant="light" size="lg">
                  {gatewaySummary.badge}
                </Badge>
              </Group>
              <Text size="sm" c="dimmed">
                {gateway?.note ||
                  "Translate-only Arc↔AllStar adapter. Never owns PTT or GPIO."}
              </Text>
              {gateway?.refused ? (
                <Alert color="red" title="Gateway refused">
                  {gateway.refused}
                </Alert>
              ) : null}
              {gateway?.error ? (
                <Alert color="red" title="Lab error">
                  {gateway.error}
                </Alert>
              ) : null}
              <Stats>
                <Stat label="Phase" hint="Scaffold phase from the research plan.">
                  {gateway?.phase ?? "—"}
                </Stat>
                <Stat label="Lab" hint="Localhost Arc↔USRP translate loop (no RF).">
                  {gateway?.running || gateway?.wired ? "running" : "stopped"}
                </Stat>
                <Stat
                  label="AMI mirror"
                  hint="Arc link.connect/disconnect → AllStar ilink. Off unless enabled and a client is attached."
                >
                  {gateway?.ami?.enabled
                    ? gateway.ami.attached
                      ? "attached"
                      : "on (no client)"
                    : "off"}
                </Stat>
                <Stat label="Faces keyed" hint="Arc and USRP keyup state inside the translate lab.">
                  {`Arc ${gateway?.arc_keyed ? "up" : "down"} · USRP ${
                    gateway?.usrp_keyed ? "up" : "down"
                  }`}
                </Stat>
              </Stats>
              {gateway?.ami?.last ? (
                <Text size="sm" c="dimmed">
                  Last AMI {gateway.ami.last.ok ? "ok" : "refused"}:{" "}
                  {gateway.ami.last.action || "—"}
                  {gateway.ami.last.asl_node ? ` → node ${gateway.ami.last.asl_node}` : ""}
                  {gateway.ami.last.reason ? ` (${gateway.ami.last.reason})` : ""}
                </Text>
              ) : null}
            </Stack>
          </Card>
        ) : null}

        {showDmrLive ? (
          <Card withBorder padding="lg" radius="md" component="section" aria-label="DMR gateway">
            <Stack gap="md">
              <Group justify="space-between" align="center" wrap="wrap">
                <Title order={2} className="mor-card-title" style={{ margin: 0 }}>
                  DMR gateway
                </Title>
                <Badge color={dmrSummary.color} variant="light" size="lg">
                  {dmrSummary.badge}
                </Badge>
              </Group>
              <Text size="sm" c="dimmed">
                {dmrGateway?.note ||
                  "Translate-only Arc↔DMR adapter. Never owns PTT or GPIO."}
              </Text>
              {dmrGateway?.refused ? (
                <Alert color="red" title="Gateway refused">
                  {dmrGateway.refused}
                </Alert>
              ) : null}
              <Stats>
                <Stat label="Phase">{dmrGateway?.phase ?? "—"}</Stat>
                <Stat label="Lab">
                  {dmrGateway?.running || dmrGateway?.wired ? "running" : "stopped"}
                </Stat>
                <Stat label="Link mirror" hint="Arc link.* → injected DMR talkgroup client.">
                  {dmrGateway?.link?.enabled
                    ? dmrGateway.link.attached
                      ? "attached"
                      : "on (no client)"
                    : "off"}
                </Stat>
                <Stat label="Faces keyed">
                  {`Arc ${dmrGateway?.arc_keyed ? "up" : "down"} · USRP ${
                    dmrGateway?.usrp_keyed ? "up" : "down"
                  }`}
                </Stat>
              </Stats>
            </Stack>
          </Card>
        ) : null}

        {showEcholinkLive ? (
          <Card
            withBorder
            padding="lg"
            radius="md"
            component="section"
            aria-label="EchoLink gateway"
          >
            <Stack gap="md">
              <Group justify="space-between" align="center" wrap="wrap">
                <Title order={2} className="mor-card-title" style={{ margin: 0 }}>
                  EchoLink gateway
                </Title>
                <Badge color={echolinkSummary.color} variant="light" size="lg">
                  {echolinkSummary.badge}
                </Badge>
              </Group>
              <Text size="sm" c="dimmed">
                {echolinkGateway?.note ||
                  "Translate-only Arc↔EchoLink adapter. Never owns PTT or GPIO."}
              </Text>
              {echolinkGateway?.refused ? (
                <Alert color="red" title="Gateway refused">
                  {echolinkGateway.refused}
                </Alert>
              ) : null}
              <Stats>
                <Stat label="Phase">{echolinkGateway?.phase ?? "—"}</Stat>
                <Stat label="Lab">
                  {echolinkGateway?.running || echolinkGateway?.wired ? "running" : "stopped"}
                </Stat>
                <Stat
                  label="Link mirror"
                  hint="Arc link.* → ASL EchoLink nodes (3xxxxxx only)."
                >
                  {echolinkGateway?.link?.enabled
                    ? echolinkGateway.link.attached
                      ? "attached"
                      : "on (no client)"
                    : "off"}
                </Stat>
                <Stat label="Faces keyed">
                  {`Arc ${echolinkGateway?.arc_keyed ? "up" : "down"} · USRP ${
                    echolinkGateway?.usrp_keyed ? "up" : "down"
                  }`}
                </Stat>
              </Stats>
            </Stack>
          </Card>
        ) : null}

        <Card
          withBorder
          padding="lg"
          radius="md"
          component="form"
          onSubmit={(event) => {
            event.preventDefault();
            void slice.submit();
          }}
        >
          <Stack gap="md">
            <Group justify="space-between" align="flex-start" wrap="wrap">
              <Title order={2} className="mor-card-title" style={{ margin: 0 }}>
                Configuration
              </Title>
              <InfoNote>
                Turn Arc on, set this site&apos;s listen port, then add peers. Everything else lives under
                Advanced. PTT and local COS stay on the core — Arc never owns the transmitter.
              </InfoNote>
            </Group>
            <Switch
              label="Enable Arc peer linking"
              checked={slice.values.arc_enabled}
              onChange={(event) => slice.setField("arc_enabled", event.currentTarget.checked)}
            />
            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <NumberInput
                label={labeled("Site ID", "Issued u32 site id. 0 means unset.")}
                value={slice.values.arc_site_id}
                min={0}
                max={0xffffffff}
                onChange={(value) => slice.setField("arc_site_id", typeof value === "number" ? value : 0)}
              />
              <NumberInput
                label={labeled("Listen port", "Local UDP port. 0 means do not bind.")}
                value={slice.values.arc_listen_port}
                min={0}
                max={65535}
                onChange={(value) => slice.setField("arc_listen_port", typeof value === "number" ? value : 0)}
              />
              <Select
                label={labeled(
                  "TX codec",
                  "Preferred outbound LinkAudio codec. Peers negotiate; Opus NB is the default.",
                )}
                data={CODEC_OPTIONS}
                value={slice.values.arc_tx_codec}
                onChange={(value) => slice.setField("arc_tx_codec", value ?? "opus_nb")}
                allowDeselect={false}
              />
              <Switch
                label={labeled(
                  "Start the handshake",
                  "This site is the Noise initiator. Leave off when the peer dials you.",
                )}
                checked={slice.values.arc_noise_initiator}
                onChange={(event) => slice.setField("arc_noise_initiator", event.currentTarget.checked)}
              />
            </SimpleGrid>
            <Title order={3} mt="sm">
              Peers
            </Title>
            <Text size="sm" c="dimmed">
              Each enabled row with a host:port (or site id for relay dial) gets its own session on the
              listen port. First enabled dialable row is primary.
            </Text>
            {peerPins.length === 0 ? (
              <EmptyState
                action={
                  <Button
                    type="button"
                    size="xs"
                    variant="default"
                    onClick={() => setPeerPins([emptyPeerPin()])}
                  >
                    Add peer
                  </Button>
                }
              >
                No peers yet. Add a pin with host and port (or site id for relay dial).
              </EmptyState>
            ) : narrowPeers ? (
              <Stack gap="md">
                {peerPins.map((row, index) => (
                  <Card key={index} withBorder padding="md" radius="md">
                    <Stack gap="sm">
                      <Group justify="space-between" wrap="wrap">
                        <Switch
                          checked={row.enabled}
                          onChange={(event) =>
                            updatePeerPin(index, { enabled: event.currentTarget.checked })
                          }
                          label="On"
                          aria-label={`Enable peer ${index + 1}`}
                        />
                        <Button
                          size="compact-sm"
                          color="red"
                          variant="subtle"
                          onClick={() => setPeerPins(peerPins.filter((_, i) => i !== index))}
                        >
                          Remove
                        </Button>
                      </Group>
                      <TextInput
                        label="Label"
                        value={row.label}
                        maxLength={40}
                        placeholder="Optional"
                        onChange={(event) => updatePeerPin(index, { label: event.currentTarget.value })}
                      />
                      <SimpleGrid cols={2} spacing="sm">
                        <TextInput
                          label="Host"
                          value={row.host}
                          placeholder="host or IP"
                          onChange={(event) => updatePeerPin(index, { host: event.currentTarget.value })}
                        />
                        <NumberInput
                          label="Port"
                          value={row.port}
                          min={0}
                          max={65535}
                          onChange={(value) =>
                            updatePeerPin(index, { port: typeof value === "number" ? value : 0 })
                          }
                        />
                      </SimpleGrid>
                      <NumberInput
                        label="Site ID"
                        value={row.site_id}
                        min={0}
                        max={0xffffffff}
                        onChange={(value) =>
                          updatePeerPin(index, { site_id: typeof value === "number" ? value : 0 })
                        }
                      />
                      <TextInput
                        label={labeled("Pubkey", "Optional 64-hex static public key pin for IK / TOFU.")}
                        value={row.static_pubkey}
                        placeholder="64 hex"
                        onChange={(event) =>
                          updatePeerPin(index, { static_pubkey: event.currentTarget.value })
                        }
                      />
                    </Stack>
                  </Card>
                ))}
                <Button
                  type="button"
                  variant="subtle"
                  disabled={peerPins.length >= 16}
                  onClick={() => setPeerPins([...peerPins, emptyPeerPin()])}
                >
                  Add peer
                </Button>
              </Stack>
            ) : (
              <>
                <Table.ScrollContainer minWidth={640}>
                  <Table striped highlightOnHover>
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>Label</Table.Th>
                        <Table.Th>Host</Table.Th>
                        <Table.Th>Port</Table.Th>
                        <Table.Th>Site ID</Table.Th>
                        <Table.Th>Pubkey</Table.Th>
                        <Table.Th>On</Table.Th>
                        <ActionsHeader />
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {peerPins.map((row, index) => (
                        <Table.Tr key={index}>
                          <Table.Td>
                            <TextInput
                              value={row.label}
                              maxLength={40}
                              placeholder="Optional"
                              onChange={(event) =>
                                updatePeerPin(index, { label: event.currentTarget.value })
                              }
                            />
                          </Table.Td>
                          <Table.Td>
                            <TextInput
                              value={row.host}
                              placeholder="host or IP"
                              onChange={(event) =>
                                updatePeerPin(index, { host: event.currentTarget.value })
                              }
                            />
                          </Table.Td>
                          <Table.Td>
                            <NumberInput
                              value={row.port}
                              min={0}
                              max={65535}
                              onChange={(value) =>
                                updatePeerPin(index, { port: typeof value === "number" ? value : 0 })
                              }
                            />
                          </Table.Td>
                          <Table.Td>
                            <NumberInput
                              value={row.site_id}
                              min={0}
                              max={0xffffffff}
                              onChange={(value) =>
                                updatePeerPin(index, {
                                  site_id: typeof value === "number" ? value : 0,
                                })
                              }
                            />
                          </Table.Td>
                          <Table.Td>
                            <TextInput
                              value={row.static_pubkey}
                              placeholder="64 hex"
                              onChange={(event) =>
                                updatePeerPin(index, { static_pubkey: event.currentTarget.value })
                              }
                            />
                          </Table.Td>
                          <Table.Td>
                            <Switch
                              checked={row.enabled}
                              onChange={(event) =>
                                updatePeerPin(index, { enabled: event.currentTarget.checked })
                              }
                              aria-label={`Enable peer ${index + 1}`}
                            />
                          </Table.Td>
                          <Table.Td>
                            <Button
                              size="compact-sm"
                              color="red"
                              variant="subtle"
                              onClick={() => setPeerPins(peerPins.filter((_, i) => i !== index))}
                            >
                              Remove
                            </Button>
                          </Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
                <Group>
                  <Button
                    type="button"
                    variant="subtle"
                    disabled={peerPins.length >= 16}
                    onClick={() => setPeerPins([...peerPins, emptyPeerPin()])}
                  >
                    Add peer
                  </Button>
                </Group>
              </>
            )}

            <Accordion variant="separated" radius="md" multiple>
              <Accordion.Item value="security">
                <Accordion.Control>Security</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap="md">
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                      <Select
                        label={labeled(
                          "Noise pattern",
                          "XX discovers keys on first connect. IK needs the peer static pubkey pinned.",
                        )}
                        data={NOISE_PATTERN_OPTIONS}
                        value={slice.values.arc_noise_pattern === "ik" ? "ik" : "xx"}
                        onChange={(value) =>
                          slice.setField("arc_noise_pattern", value === "ik" ? "ik" : "xx")
                        }
                        allowDeselect={false}
                      />
                      <NumberInput
                        label={labeled(
                          "Talkgroup ID",
                          "Advertised after session up (0 = none). Relay fanout uses ARCR.",
                        )}
                        value={slice.values.arc_talkgroup_id}
                        min={0}
                        max={0xffffffff}
                        onChange={(value) =>
                          slice.setField("arc_talkgroup_id", typeof value === "number" ? value : 0)
                        }
                      />
                      <TextInput
                        label={labeled(
                          "Site static key (hex)",
                          keySet
                            ? "Write-only. Leave blank to keep the saved key; paste a new 64-hex value to replace."
                            : "Optional persistent X25519 private key (64 hex). Empty = ephemeral each start.",
                        )}
                        type="password"
                        autoComplete="new-password"
                        placeholder={keySet ? "******" : undefined}
                        description={
                          keySet
                            ? "A key is saved on this site. It is never returned by GET /api/config or backups."
                            : undefined
                        }
                        value={slice.values.arc_site_static_key}
                        onChange={(event) =>
                          slice.setField("arc_site_static_key", event.currentTarget.value)
                        }
                      />
                      <TextInput
                        label={labeled(
                          "Peer static pubkey (hex)",
                          "Pin for IK / TOFU on the primary peer. Prefer the peer table pubkey column.",
                        )}
                        value={slice.values.arc_peer_static_pubkey}
                        onChange={(event) =>
                          slice.setField("arc_peer_static_pubkey", event.currentTarget.value)
                        }
                      />
                    </SimpleGrid>
                    {keySet ? (
                      <Button
                        type="button"
                        variant="subtle"
                        color="red"
                        onClick={() => {
                          void (async () => {
                            try {
                              await api("/api/config", {
                                method: "PUT",
                                json: { clear_arc_site_static_key: true },
                              });
                              slice.setField("arc_site_static_key", "");
                              notifySuccess("Site static key cleared");
                              await refresh();
                            } catch (error) {
                              notifyError(error);
                            }
                          })();
                        }}
                      >
                        Clear saved site static key
                      </Button>
                    ) : null}
                    <Switch
                      label="Emit private presence.announce after session up"
                      checked={slice.values.arc_presence_enabled}
                      onChange={(event) =>
                        slice.setField("arc_presence_enabled", event.currentTarget.checked)
                      }
                    />
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>

              <Accordion.Item value="audio">
                <Accordion.Control>Audio</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap="md">
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                      <NumberInput
                        label={labeled("RX gain (dB)", "Soft limiter gain on Arc RX before the mixer.")}
                        value={slice.values.arc_rx_gain_db}
                        min={-24}
                        max={24}
                        decimalScale={1}
                        onChange={(value) =>
                          slice.setField("arc_rx_gain_db", typeof value === "number" ? value : 0)
                        }
                      />
                      <NumberInput
                        label={labeled("RX ceiling", "Peak ceiling for Arc RX soft limit (0–1).")}
                        value={slice.values.arc_rx_ceiling}
                        min={0.01}
                        max={1}
                        step={0.01}
                        decimalScale={2}
                        onChange={(value) =>
                          slice.setField("arc_rx_ceiling", typeof value === "number" ? value : 0.95)
                        }
                      />
                    </SimpleGrid>
                    <Switch
                      label="Allow localhost spike self-check"
                      checked={slice.values.arc_spike_loopback}
                      onChange={(event) =>
                        slice.setField("arc_spike_loopback", event.currentTarget.checked)
                      }
                    />
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>

              <Accordion.Item value="relay">
                <Accordion.Control>ARCR relay</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap="md">
                    <Text size="sm" c="dimmed">
                      Optional ciphertext-only relay for fan-out and dial-through. Separate from the peer
                      listen port.
                    </Text>
                    <Switch
                      label="Enable ARCR relay"
                      checked={slice.values.arc_relay_enabled}
                      onChange={(event) =>
                        slice.setField("arc_relay_enabled", event.currentTarget.checked)
                      }
                    />
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                      <NumberInput
                        label={labeled(
                          "Relay listen port",
                          "UDP port for the self-hosted ARCR relay. 0 = off.",
                        )}
                        value={slice.values.arc_relay_listen_port}
                        min={0}
                        max={65535}
                        onChange={(value) =>
                          slice.setField(
                            "arc_relay_listen_port",
                            typeof value === "number" ? value : 0,
                          )
                        }
                      />
                      <TextInput
                        label={labeled(
                          "Outbound relay host",
                          "Dial-through relay hostname when not peer-direct.",
                        )}
                        value={slice.values.arc_outbound_relay_host}
                        onChange={(event) =>
                          slice.setField("arc_outbound_relay_host", event.currentTarget.value)
                        }
                      />
                      <NumberInput
                        label={labeled("Outbound relay port", "Dial-through relay UDP port.")}
                        value={slice.values.arc_outbound_relay_port}
                        min={0}
                        max={65535}
                        onChange={(value) =>
                          slice.setField(
                            "arc_outbound_relay_port",
                            typeof value === "number" ? value : 0,
                          )
                        }
                      />
                    </SimpleGrid>
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>

              <Accordion.Item value="health">
                <Accordion.Control>Path health</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap="md">
                    <Switch
                      label="Accept DTMF from linked Arc sites (macros)"
                      description="Default off. Remote DTMF must not key local macros unless you opt in."
                      checked={slice.values.arc_accept_dtmf_from_link}
                      onChange={(event) =>
                        slice.setField("arc_accept_dtmf_from_link", event.currentTarget.checked)
                      }
                    />
                    <Textarea
                      label={labeled(
                        "Deny site IDs",
                        "Comma-separated Arc site_ids refused on session setup (local list).",
                      )}
                      minRows={2}
                      value={(slice.values.arc_deny_site_ids || []).join(", ")}
                      onChange={(event) => {
                        const ids = event.currentTarget.value
                          .split(/[\s,]+/)
                          .map((part) => Number.parseInt(part, 10))
                          .filter((n) => Number.isFinite(n) && n > 0);
                        slice.setField("arc_deny_site_ids", ids);
                      }}
                    />
                    <Textarea
                      label={labeled(
                        "Deny pubkey fingerprints",
                        "Comma-separated SHA-256 hex prefixes of peer static public keys.",
                      )}
                      minRows={2}
                      value={(slice.values.arc_deny_pubkey_hashes || []).join(", ")}
                      onChange={(event) => {
                        const hashes = event.currentTarget.value
                          .split(/[\s,]+/)
                          .map((part) => part.trim().toLowerCase())
                          .filter((part) => part.length >= 8);
                        slice.setField("arc_deny_pubkey_hashes", hashes);
                      }}
                    />
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                      <NumberInput
                        label={labeled(
                          "Degraded loss ratio",
                          "0–1. Session stays up but status shows degraded.",
                        )}
                        value={slice.values.arc_degraded_loss_ratio}
                        min={0}
                        max={1}
                        step={0.05}
                        decimalScale={2}
                        onChange={(value) =>
                          slice.setField(
                            "arc_degraded_loss_ratio",
                            typeof value === "number" ? value : 0.2,
                          )
                        }
                      />
                      <NumberInput
                        label={labeled(
                          "Degraded jitter (ms)",
                          "Inter-frame gap above this marks degraded.",
                        )}
                        value={slice.values.arc_degraded_jitter_ms}
                        min={0}
                        max={5000}
                        onChange={(value) =>
                          slice.setField(
                            "arc_degraded_jitter_ms",
                            typeof value === "number" ? value : 100,
                          )
                        }
                      />
                      <NumberInput
                        label={labeled(
                          "Handshake rate limit",
                          "Max handshake datagrams per peer per 60s.",
                        )}
                        value={slice.values.arc_handshake_rate_limit}
                        min={1}
                        max={1000}
                        onChange={(value) =>
                          slice.setField(
                            "arc_handshake_rate_limit",
                            typeof value === "number" ? value : 10,
                          )
                        }
                      />
                      <NumberInput
                        label={labeled(
                          "Media rate limit",
                          "Max media datagrams per peer per second.",
                        )}
                        value={slice.values.arc_media_rate_limit}
                        min={1}
                        max={500}
                        onChange={(value) =>
                          slice.setField(
                            "arc_media_rate_limit",
                            typeof value === "number" ? value : 75,
                          )
                        }
                      />
                    </SimpleGrid>
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>

              <Accordion.Item value="bridges">
                <Accordion.Control>Optional bridges</Accordion.Control>
                <Accordion.Panel>
                  <Stack gap="md">
                    <Title order={4}>Meshtastic</Title>
                    <Text size="sm" c="dimmed">
                      Telemetry only — never voice or PTT. Needs the optional{" "}
                      <Text span fw={600} inherit>
                        moreopenrepeater[meshtastic]
                      </Text>{" "}
                      extra when talking to a real node.
                    </Text>
                    <Switch
                      label="Enable Meshtastic telemetry bridge"
                      checked={slice.values.arc_meshtastic_enabled}
                      onChange={(event) =>
                        slice.setField("arc_meshtastic_enabled", event.currentTarget.checked)
                      }
                    />
                    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                      <Select
                        label={labeled("Transport", "TCP is the default for a LAN-connected node.")}
                        data={MESH_TRANSPORT_OPTIONS}
                        value={meshTransport}
                        onChange={(value) =>
                          slice.setField(
                            "arc_meshtastic_transport",
                            value === "serial" ? "serial" : "tcp",
                          )
                        }
                        allowDeselect={false}
                      />
                      {meshTransport === "serial" ? (
                        <TextInput
                          label={labeled(
                            "Serial port",
                            "USB device path, for example /dev/ttyUSB0.",
                          )}
                          value={slice.values.arc_meshtastic_serial_port}
                          onChange={(event) =>
                            slice.setField("arc_meshtastic_serial_port", event.currentTarget.value)
                          }
                        />
                      ) : (
                        <>
                          <TextInput
                            label={labeled(
                              "TCP host",
                              "Hostname or IP of the Meshtastic TCP interface.",
                            )}
                            value={slice.values.arc_meshtastic_host}
                            onChange={(event) =>
                              slice.setField("arc_meshtastic_host", event.currentTarget.value)
                            }
                          />
                          <NumberInput
                            label={labeled("TCP port", "Meshtastic TCP port. Default 4403.")}
                            value={slice.values.arc_meshtastic_port}
                            min={0}
                            max={65535}
                            onChange={(value) =>
                              slice.setField(
                                "arc_meshtastic_port",
                                typeof value === "number" ? value : 4403,
                              )
                            }
                          />
                        </>
                      )}
                    </SimpleGrid>

                    <Title order={4}>AllStar gateway</Title>
                    <InfoNote>
                      Optional translate-only Arc↔AllStar adapter (OpenArc profile) for lab and
                      audited AMI link commands. It never owns PTT or GPIO. When production
                      wiring lands it gets a dedicated LinkAudio bus (ADR 0012), not the shared
                      Arc peer mixer.
                    </InfoNote>
                    <Switch
                      label="Enable Arc↔AllStar gateway"
                      checked={slice.values.arc_allstar_gateway_enabled}
                      onChange={(event) =>
                        slice.setField("arc_allstar_gateway_enabled", event.currentTarget.checked)
                      }
                    />
                    <Switch
                      label={labeled(
                        "Mirror Arc link commands over AMI",
                        "Maps link.connect/disconnect to AllStar ilink. Never runs DTMF macros (rpt fun).",
                      )}
                      checked={slice.values.arc_allstar_ami_mirror}
                      onChange={(event) =>
                        slice.setField("arc_allstar_ami_mirror", event.currentTarget.checked)
                      }
                    />
                    <Switch
                      label={labeled(
                        "Allow AMI disconnect-all",
                        "Off by default. When on, Arc link.disconnect_all may clear every AllStar link.",
                      )}
                      checked={slice.values.arc_allstar_ami_allow_disconnect_all}
                      onChange={(event) =>
                        slice.setField(
                          "arc_allstar_ami_allow_disconnect_all",
                          event.currentTarget.checked,
                        )
                      }
                    />
                    <Text size="sm" c="dimmed">
                      Lab USRP auto-bind (ADR 0013). Empty node/peer keeps lab UDP off — enable alone
                      does not open sockets. Stay off production AllStar USRP (34001). Suggested lab:
                      listen 127.0.0.1:34101, peer 127.0.0.1:32101.
                    </Text>
                    <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
                      <TextInput
                        label={labeled(
                          "Lab USRP listen",
                          "host:port for the lab USRP face. Empty = ephemeral 127.0.0.1:0.",
                        )}
                        placeholder="127.0.0.1:34101"
                        value={slice.values.arc_allstar_lab_usrp_listen}
                        onChange={(event) =>
                          slice.setField("arc_allstar_lab_usrp_listen", event.currentTarget.value)
                        }
                      />
                      <TextInput
                        label={labeled(
                          "Lab USRP node",
                          "host:port of the ASL/USRP peer. Required with Arc peer to bind.",
                        )}
                        placeholder="127.0.0.1:34001"
                        value={slice.values.arc_allstar_lab_usrp_node}
                        onChange={(event) =>
                          slice.setField("arc_allstar_lab_usrp_node", event.currentTarget.value)
                        }
                      />
                      <TextInput
                        label={labeled(
                          "Lab Arc peer",
                          "host:port of the localhost Arc face peer. Required with USRP node to bind.",
                        )}
                        placeholder="127.0.0.1:32101"
                        value={slice.values.arc_allstar_lab_arc_peer}
                        onChange={(event) =>
                          slice.setField("arc_allstar_lab_arc_peer", event.currentTarget.value)
                        }
                      />
                    </SimpleGrid>
                    {gateway ? (
                      <Text size="sm" c="dimmed">
                        Phase {gateway.phase ?? "?"}
                        {gateway.refused
                          ? ` · refused (${gateway.refused})`
                          : ` · lab ${gateway.running || gateway.wired ? "running" : "stopped"}`}
                        {gateway.ami?.enabled
                          ? ` · AMI mirror ${gateway.ami.attached ? "attached" : "on (no client)"}`
                          : " · AMI mirror off"}
                        {gateway.wanted === false && !gateway.refused ? " · not wanted" : ""}
                      </Text>
                    ) : null}

                    <Title order={4}>DMR gateway</Title>
                    <InfoNote>
                      OpenArc DMR profile. Localhost Arc↔USRP lab toward a DVSwitch-shaped
                      face; optional talkgroup link mirror; dedicated LinkAudio when
                      production wiring lands; never owns PTT or GPIO.
                    </InfoNote>
                    <Switch
                      label="Enable Arc↔DMR gateway"
                      checked={slice.values.arc_dmr_gateway_enabled}
                      onChange={(event) =>
                        slice.setField("arc_dmr_gateway_enabled", event.currentTarget.checked)
                      }
                    />
                    <Switch
                      label={labeled(
                        "Mirror Arc link commands to DMR talkgroups",
                        "Maps link.connect/disconnect to an injected DMR client. Never owns PTT.",
                      )}
                      checked={slice.values.arc_dmr_link_mirror}
                      onChange={(event) =>
                        slice.setField("arc_dmr_link_mirror", event.currentTarget.checked)
                      }
                    />
                    <Switch
                      label={labeled(
                        "Allow DMR disconnect-all",
                        "Off by default. When on, Arc link.disconnect_all may clear every DMR talkgroup link.",
                      )}
                      checked={slice.values.arc_dmr_allow_disconnect_all}
                      onChange={(event) =>
                        slice.setField(
                          "arc_dmr_allow_disconnect_all",
                          event.currentTarget.checked,
                        )
                      }
                    />
                    <Text size="sm" c="dimmed">
                      Lab USRP auto-bind (ADR 0013). Empty node/peer keeps lab off. Stay off production
                      DMR USRP (34011). Suggested: listen 127.0.0.1:34111, peer 127.0.0.1:32111.
                    </Text>
                    <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
                      <TextInput
                        label={labeled(
                          "DMR lab USRP listen",
                          "host:port for the lab USRP face. Empty = ephemeral 127.0.0.1:0.",
                        )}
                        placeholder="127.0.0.1:34111"
                        value={slice.values.arc_dmr_lab_usrp_listen}
                        onChange={(event) =>
                          slice.setField("arc_dmr_lab_usrp_listen", event.currentTarget.value)
                        }
                      />
                      <TextInput
                        label={labeled(
                          "DMR lab USRP node",
                          "host:port of the DVSwitch-shaped peer. Required with Arc peer to bind.",
                        )}
                        placeholder="127.0.0.1:34011"
                        value={slice.values.arc_dmr_lab_usrp_node}
                        onChange={(event) =>
                          slice.setField("arc_dmr_lab_usrp_node", event.currentTarget.value)
                        }
                      />
                      <TextInput
                        label={labeled(
                          "DMR lab Arc peer",
                          "host:port of the localhost Arc face peer. Required with USRP node to bind.",
                        )}
                        placeholder="127.0.0.1:32111"
                        value={slice.values.arc_dmr_lab_arc_peer}
                        onChange={(event) =>
                          slice.setField("arc_dmr_lab_arc_peer", event.currentTarget.value)
                        }
                      />
                    </SimpleGrid>
                    {dmrGateway ? (
                      <Text size="sm" c="dimmed">
                        Phase {dmrGateway.phase ?? "?"}
                        {dmrGateway.refused
                          ? ` · refused (${dmrGateway.refused})`
                          : ` · lab ${dmrGateway.running || dmrGateway.wired ? "running" : "stopped"}`}
                        {dmrGateway.link?.enabled
                          ? ` · link ${dmrGateway.link.attached ? "attached" : "on (no client)"}`
                          : " · link mirror off"}
                        {dmrGateway.profile ? ` · ${dmrGateway.profile}` : ""}
                      </Text>
                    ) : null}

                    <Title order={4}>EchoLink gateway</Title>
                    <InfoNote>
                      OpenArc EchoLink profile. Localhost Arc↔USRP lab (ASL-shaped face);
                      optional 3xxxxxx node mirror via injected ASL client; prefer
                      chan_echolink for reach; never owns PTT or GPIO.
                    </InfoNote>
                    <Switch
                      label="Enable Arc↔EchoLink gateway"
                      checked={slice.values.arc_echolink_gateway_enabled}
                      onChange={(event) =>
                        slice.setField("arc_echolink_gateway_enabled", event.currentTarget.checked)
                      }
                    />
                    <Switch
                      label={labeled(
                        "Mirror Arc link commands to EchoLink nodes",
                        "Maps link.connect/disconnect to ASL EchoLink node numbers (3xxxxxx). No DTMF macros.",
                      )}
                      checked={slice.values.arc_echolink_link_mirror}
                      onChange={(event) =>
                        slice.setField("arc_echolink_link_mirror", event.currentTarget.checked)
                      }
                    />
                    <Switch
                      label={labeled(
                        "Allow EchoLink disconnect-all",
                        "Off by default. When on, Arc link.disconnect_all may clear every EchoLink link.",
                      )}
                      checked={slice.values.arc_echolink_allow_disconnect_all}
                      onChange={(event) =>
                        slice.setField(
                          "arc_echolink_allow_disconnect_all",
                          event.currentTarget.checked,
                        )
                      }
                    />
                    <Text size="sm" c="dimmed">
                      Lab USRP auto-bind (ADR 0013). Empty node/peer keeps lab off. Suggested lab ports:
                      listen 127.0.0.1:34121, peer 127.0.0.1:32121.
                    </Text>
                    <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
                      <TextInput
                        label={labeled(
                          "EchoLink lab USRP listen",
                          "host:port for the lab USRP face. Empty = ephemeral 127.0.0.1:0.",
                        )}
                        placeholder="127.0.0.1:34121"
                        value={slice.values.arc_echolink_lab_usrp_listen}
                        onChange={(event) =>
                          slice.setField("arc_echolink_lab_usrp_listen", event.currentTarget.value)
                        }
                      />
                      <TextInput
                        label={labeled(
                          "EchoLink lab USRP node",
                          "host:port of the ASL-shaped peer. Required with Arc peer to bind.",
                        )}
                        placeholder="127.0.0.1:34021"
                        value={slice.values.arc_echolink_lab_usrp_node}
                        onChange={(event) =>
                          slice.setField("arc_echolink_lab_usrp_node", event.currentTarget.value)
                        }
                      />
                      <TextInput
                        label={labeled(
                          "EchoLink lab Arc peer",
                          "host:port of the localhost Arc face peer. Required with USRP node to bind.",
                        )}
                        placeholder="127.0.0.1:32121"
                        value={slice.values.arc_echolink_lab_arc_peer}
                        onChange={(event) =>
                          slice.setField("arc_echolink_lab_arc_peer", event.currentTarget.value)
                        }
                      />
                    </SimpleGrid>
                    {echolinkGateway ? (
                      <Text size="sm" c="dimmed">
                        Phase {echolinkGateway.phase ?? "?"}
                        {echolinkGateway.refused
                          ? ` · refused (${echolinkGateway.refused})`
                          : ` · lab ${
                              echolinkGateway.running || echolinkGateway.wired
                                ? "running"
                                : "stopped"
                            }`}
                        {echolinkGateway.link?.enabled
                          ? ` · link ${
                              echolinkGateway.link.attached ? "attached" : "on (no client)"
                            }`
                          : " · link mirror off"}
                        {echolinkGateway.via ? ` · via ${echolinkGateway.via}` : ""}
                        {echolinkGateway.profile ? ` · ${echolinkGateway.profile}` : ""}
                      </Text>
                    ) : null}
                  </Stack>
                </Accordion.Panel>
              </Accordion.Item>
            </Accordion>

            <ConfigActions dirty={slice.dirty} saving={slice.saving} onReset={slice.reset} />
          </Stack>
        </Card>
      </Stack>
    </Page>
  );
}

export default Arc;

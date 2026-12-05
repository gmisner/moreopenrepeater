import {
  Alert,
  Badge,
  Card,
  Group,
  NumberInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { ConfigActions } from "../components/ConfigActions";
import { labeled } from "../components/FieldHint";
import { ErrorCard, LoadingBlock } from "../components/StateCards";
import { useConfigSlice } from "../config";
import { Page } from "../layout/AppShell";

/** Background status refresh — keep light for on-Pi Chromium. */
const REFRESH_MS = 10_000;

type ArcPeerRow = {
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
  link_state: "down" | "up" | "keyed" | string;
  node_id: string;
  started: boolean;
  blocked_reason: string | null;
  peers: ArcPeerRow[];
  transport: Record<string, unknown> | null;
  relay: Record<string, unknown> | null;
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
};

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
};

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
  if (status.link_state === "up") {
    return { badge: "Linked", color: "green", text: "Peer session is linked." };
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
  const peer = status?.peers?.[0];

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
                  <Stat label="Link state" hint="down, up, or keyed from the peer session.">
                    {status.link_state}
                  </Stat>
                  <Stat label="Site ID" hint="Issued site identifier for this node.">
                    {status.site_id || "unset"}
                  </Stat>
                  <Stat label="Listen port" hint="Local UDP bind for Arc media and control.">
                    {status.listen_port || "unset"}
                  </Stat>
                  <Stat label="Peer" hint="Pinned peer host:port when configured.">
                    {status.peer_host
                      ? status.peer_port
                        ? `${status.peer_host}:${status.peer_port}`
                        : status.peer_host
                      : "—"}
                  </Stat>
                  <Stat label="TX codec" hint="Preferred outbound media codec.">
                    {status.tx_codec}
                  </Stat>
                  <Stat label="Via relay" hint="Outbound dial-through ARCR relay.">
                    {status.via_outbound_relay ? "yes" : "no"}
                  </Stat>
                </Stats>
                {peer ? (
                  <Text size="sm" c="dimmed">
                    Session {peer.session_ready ? "ready" : "not ready"} · {peerLabel(peer)}
                    {peer.keyed ? " · remote keyed" : ""}
                    {peer.opus_wb ? " · Opus WB" : peer.opus_nb ? " · Opus NB" : ""}
                  </Text>
                ) : null}
              </>
            ) : null}
          </Stack>
        </Card>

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
            <Title order={2} className="mor-card-title" style={{ margin: 0 }}>
              Peer link
            </Title>
            <Text size="sm" c="dimmed">
              Default off. Enable only on Amateur / Part 97 style services. PTT and local COS stay on the
              core; Arc only exchanges link events and optional LinkAudio over the API.
            </Text>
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
              <TextInput
                label={labeled("Peer host", "Pinned peer hostname or IP. Empty means no direct peer.")}
                value={slice.values.arc_peer_host}
                onChange={(event) => slice.setField("arc_peer_host", event.currentTarget.value)}
              />
              <NumberInput
                label={labeled("Peer port", "Pinned peer UDP port. 0 means unset.")}
                value={slice.values.arc_peer_port}
                min={0}
                max={65535}
                onChange={(value) => slice.setField("arc_peer_port", typeof value === "number" ? value : 0)}
              />
              <NumberInput
                label={labeled("Peer site ID", "Remote site id when dialing through a relay.")}
                value={slice.values.arc_peer_site_id}
                min={0}
                max={0xffffffff}
                onChange={(value) => slice.setField("arc_peer_site_id", typeof value === "number" ? value : 0)}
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
            </SimpleGrid>
            <Switch
              label="Noise initiator (this side starts the handshake)"
              checked={slice.values.arc_noise_initiator}
              onChange={(event) => slice.setField("arc_noise_initiator", event.currentTarget.checked)}
            />
            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <NumberInput
                label={labeled("RX gain (dB)", "Soft limiter gain on Arc RX before the mixer.")}
                value={slice.values.arc_rx_gain_db}
                min={-24}
                max={24}
                decimalScale={1}
                onChange={(value) => slice.setField("arc_rx_gain_db", typeof value === "number" ? value : 0)}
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
              onChange={(event) => slice.setField("arc_spike_loopback", event.currentTarget.checked)}
            />

            <Title order={3} mt="sm">
              ARCR relay
            </Title>
            <Text size="sm" c="dimmed">
              Optional ciphertext-only relay for fan-out and dial-through. Separate from the peer listen
              port.
            </Text>
            <Switch
              label="Enable ARCR relay"
              checked={slice.values.arc_relay_enabled}
              onChange={(event) => slice.setField("arc_relay_enabled", event.currentTarget.checked)}
            />
            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <NumberInput
                label={labeled("Relay listen port", "UDP port for the self-hosted ARCR relay. 0 = off.")}
                value={slice.values.arc_relay_listen_port}
                min={0}
                max={65535}
                onChange={(value) =>
                  slice.setField("arc_relay_listen_port", typeof value === "number" ? value : 0)
                }
              />
              <TextInput
                label={labeled("Outbound relay host", "Dial-through relay hostname when not peer-direct.")}
                value={slice.values.arc_outbound_relay_host}
                onChange={(event) => slice.setField("arc_outbound_relay_host", event.currentTarget.value)}
              />
              <NumberInput
                label={labeled("Outbound relay port", "Dial-through relay UDP port.")}
                value={slice.values.arc_outbound_relay_port}
                min={0}
                max={65535}
                onChange={(value) =>
                  slice.setField("arc_outbound_relay_port", typeof value === "number" ? value : 0)
                }
              />
            </SimpleGrid>

            <ConfigActions dirty={slice.dirty} saving={slice.saving} onReset={slice.reset} />
          </Stack>
        </Card>
      </Stack>
    </Page>
  );
}

export default Arc;

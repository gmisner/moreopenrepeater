import { Alert, Badge, Button, Card, Group, SimpleGrid, Stack, Table, Text } from "@mantine/core";
import { copyToClipboard } from "../../clipboard";
import { notifyError, notifySuccess } from "../../config";
import { EmptyState } from "../EmptyState";
import { labeled } from "../FieldHint";
import { GLITCH_SHORT } from "./constants";
import type { AudioCrossingDirection, AudioDiagnostics, GlitchCounter } from "./types";
import { useAudioDiagnostics } from "./useAudioDiagnostics";

export { DIAGNOSTICS_POLL_MS } from "./useAudioDiagnostics";
const COUNTERS: GlitchCounter[] = [
  "dropped_input_blocks",
  "starved_output_blocks",
  "input_overflows",
  "output_underflows",
];
const EVENTS_SHOWN = 10;
const USB_EVENTS_SHOWN = 8;

function usbKindLabel(kind: string): string {
  const labels: Record<string, string> = {
    disconnect: "Disconnect",
    reopen: "Reopened",
    stream_died: "Stream died",
    restarting: "Restarting audio",
    watchdog_stalled: "Watchdog stalled",
    reset: "USB reset",
    kernel_usb: "Kernel (USB)",
  };
  return labels[kind] ?? kind.replace(/_/g, " ");
}

type Side = AudioDiagnostics["repeater"] | AudioDiagnostics["linked_radio"];

function sideState(side: Side): { label: string; color: string } {
  if (!side.available) return { label: "Unavailable", color: "gray" };
  if (!side.enabled) return { label: "Off", color: "gray" };
  if (side.error) return { label: "Problem", color: "red" };
  if (side.running) return { label: "Running", color: "green" };
  return { label: "Stopped", color: "yellow" };
}

function rateText(side: Side): string {
  const device = side.device_sample_rate ?? side.sample_rate;
  if (device == null) return "—";
  if (side.sample_rate == null || device === side.sample_rate) return `${device / 1000} kHz`;
  return `device ${device / 1000} kHz → ${side.sample_rate / 1000} kHz`;
}

/** "never", "12 s ago", "3 min ago": how long ago something last happened. */
export function agoText(seconds: number | null): string {
  if (seconds == null) return "never";
  if (seconds < 90) return `${Math.max(0, Math.round(seconds))} s ago`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`;
  return `${Math.round(seconds / 3600)} h ago`;
}

function SideCard({
  title,
  side,
  previous,
  activity,
}: {
  title: string;
  side: Side;
  previous: Side | null;
  activity: string;
}) {
  const state = sideState(side);
  return (
    <Card withBorder padding="md" radius="md">
      <Stack gap="xs">
        <Group justify="space-between" align="center">
          <Text component="h3" fw={600}>
            {title}
          </Text>
          <Badge color={state.color} variant="light">
            {state.label}
          </Badge>
        </Group>
        {side.error ? (
          <Text size="sm" c="red">
            {side.error}
          </Text>
        ) : null}
        <Group gap="lg">
          <div>
            <Text size="xs" c="dimmed">
              Receive level
            </Text>
            <Text className="mor-num" fw={700}>
              {side.running ? `${side.rx_level_db.toFixed(0)} dB` : "—"}
            </Text>
          </div>
          <div>
            <Text size="xs" c="dimmed">
              Doing
            </Text>
            <Text fw={600}>{side.running ? activity : "—"}</Text>
          </div>
          <div>
            <Text size="xs" c="dimmed">
              Sample rate
            </Text>
            <Text fw={600}>{side.running ? rateText(side) : "—"}</Text>
          </div>
        </Group>
        <Table withTableBorder={false} verticalSpacing={4}>
          <Table.Tbody>
            {COUNTERS.map((counter) => {
              const delta = previous ? side[counter] - previous[counter] : 0;
              return (
                <Table.Tr key={counter}>
                  <Table.Td>{GLITCH_SHORT[counter]}</Table.Td>
                  <Table.Td className="mor-num" ta="right">
                    {side[counter]}
                  </Table.Td>
                  <Table.Td w={110}>
                    {delta > 0 ? (
                      <Badge color="orange" variant="light" title="Since the last reading">
                        +{delta} now
                      </Badge>
                    ) : null}
                  </Table.Td>
                </Table.Tr>
              );
            })}
            <Table.Tr>
              <Table.Td>Audio restarts since the core started</Table.Td>
              <Table.Td className="mor-num" ta="right">
                {side.stream_restarts}
              </Table.Td>
              <Table.Td />
            </Table.Tr>
            {"ptt_keyed_count" in side ? (
              <Table.Tr>
                <Table.Td>Times keyed since the core started</Table.Td>
                <Table.Td className="mor-num" ta="right">
                  {side.ptt_keyed_count}
                </Table.Td>
                <Table.Td w={110}>
                  <Text size="xs" c="dimmed">
                    last {agoText(side.ptt_last_keyed_seconds_ago)}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ) : null}
          </Table.Tbody>
        </Table>
      </Stack>
    </Card>
  );
}

function CrossingRow({ label, direction }: { label: string; direction: AudioCrossingDirection }) {
  return (
    <Table.Tr>
      <Table.Td>{label}</Table.Td>
      <Table.Td className="mor-num">{direction.waiting_blocks}</Table.Td>
      <Table.Td className="mor-num">{direction.overwritten_blocks}</Table.Td>
      <Table.Td className="mor-num">
        {direction.moved_blocks === 0
          ? "none yet"
          : `${direction.moved_blocks} (last ${agoText(direction.last_moved_seconds_ago)})`}
      </Table.Td>
      <Table.Td className="mor-num">{direction.played_ms.toFixed(0)} ms</Table.Td>
      <Table.Td className="mor-num">{direction.queued_ms.toFixed(0)} ms</Table.Td>
      <Table.Td className="mor-num">{direction.dropped_ms.toFixed(0)} ms</Table.Td>
    </Table.Tr>
  );
}

/** Repeater vs linked radio, polled about once a second while `active` (its tab is showing). */
export function AudioDiagnosticsCard({ active }: { active: boolean }) {
  const { snapshot, previous, failed } = useAudioDiagnostics(active);

  const copyJson = async () => {
    if (!snapshot) return;
    try {
      await copyToClipboard(JSON.stringify(snapshot, null, 2));
      notifySuccess("Diagnostics copied");
    } catch (error) {
      notifyError(error);
    }
  };

  const repeater = snapshot?.repeater;
  const link = snapshot?.linked_radio;
  const repeaterActivity = repeater?.transmitting ? "Transmitting" : repeater?.cos_open ? "Receiving" : "Idle";
  const linkActivity = link?.transmitting
    ? link.receiving
      ? "Transmitting and receiving"
      : "Transmitting"
    : link?.receiving
      ? "Receiving"
      : "Idle";
  const events = repeater?.glitch_events.slice(0, EVENTS_SHOWN) ?? [];

  return (
    <Card withBorder padding="lg" radius="md">
      <Stack gap="md">
        <Group justify="space-between" align="baseline">
          <Text component="h2" className="mor-card-title">
            {labeled(
              "Audio diagnostics",
              <>
                The repeater and the linked radio each run their own sound card. If the linked radio's counters climb
                or its receive level swings while it transmits, but the repeater's stay flat, the trouble is RF or USB
                on the link side, not the repeater's audio.
              </>,
            )}
          </Text>
          <Group gap="sm">
            {snapshot ? (
              <Text size="xs" c="dimmed">
                Updated {new Date(snapshot.generated_at * 1000).toLocaleTimeString()}
              </Text>
            ) : null}
            <Button size="xs" variant="default" onClick={() => void copyJson()} disabled={!snapshot}>
              Copy JSON
            </Button>
          </Group>
        </Group>
        {failed ? (
          <Text size="sm" c="red">
            Couldn't read diagnostics: {failed}
          </Text>
        ) : null}
        {snapshot?.meta.hints.length ? (
          <Alert color="yellow" title="Sound card dropouts">
            <Stack gap={4}>
              {snapshot.meta.hints.map((hint) => (
                <Text size="sm" key={hint}>
                  {hint}
                </Text>
              ))}
            </Stack>
          </Alert>
        ) : null}
        {repeater && link ? (
          <>
            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <SideCard
                title="Repeater"
                side={repeater}
                previous={previous?.repeater ?? null}
                activity={repeaterActivity}
              />
              <SideCard
                title="Linked radio"
                side={link}
                previous={previous?.linked_radio ?? null}
                activity={linkActivity}
              />
            </SimpleGrid>
            <Stack gap="xs">
              <Text component="h3" fw={600}>
                {labeled(
                  "Between the two radios",
                  <>
                    Audio crosses between the repeater and the linked radio in 20 ms blocks. Late blocks mean the
                    software fell behind; dropped audio means one side was running ahead of the other. Zero late and
                    dropped only counts if audio crossed: check Crossed and Played out went up while someone was
                    talking.
                  </>,
                )}
              </Text>
              {snapshot.crossing ? (
                <Table withTableBorder={false} verticalSpacing={4}>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Direction</Table.Th>
                      <Table.Th>Waiting</Table.Th>
                      <Table.Th>Late blocks</Table.Th>
                      <Table.Th>Crossed</Table.Th>
                      <Table.Th>Played out</Table.Th>
                      <Table.Th>Queued</Table.Th>
                      <Table.Th>Dropped</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    <CrossingRow label="Repeater → linked radio" direction={snapshot.crossing.repeater_to_link} />
                    <CrossingRow label="Linked radio → repeater" direction={snapshot.crossing.link_to_repeater} />
                  </Table.Tbody>
                </Table>
              ) : (
                <Text size="sm" c="dimmed">
                  Shown while the linked radio is running.
                </Text>
              )}
            </Stack>
            <Stack gap="xs">
              <Text component="h3" fw={600}>
                {labeled(
                  "Recent USB drops",
                  <>
                    Kernel USB lines (when the core can read the host log) plus structured events such as CM108 reopen
                    and audio stream death. A reopen within a few seconds of a disconnect is paired in the table.
                  </>,
                )}
              </Text>
              {snapshot.usb_timeline.kernel_error ? (
                <Text size="sm" c="dimmed">
                  Host kernel log: {snapshot.usb_timeline.kernel_error}
                </Text>
              ) : null}
              {snapshot.usb_timeline.events.length ? (
                <Table striped withTableBorder={false} verticalSpacing={4}>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>When</Table.Th>
                      <Table.Th>What</Table.Th>
                      <Table.Th>Source</Table.Th>
                      <Table.Th>Detail</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {snapshot.usb_timeline.events.slice(0, USB_EVENTS_SHOWN).map((event) => (
                      <Table.Tr key={`${event.at}-${event.kind}-${event.detail.slice(0, 24)}`}>
                        <Table.Td>{agoText(event.seconds_ago)}</Table.Td>
                        <Table.Td>
                          {usbKindLabel(event.kind)}
                          {event.paired_disconnect_seconds_ago != null ? (
                            <Text span size="xs" c="dimmed">
                              {" "}
                              (drop {agoText(event.paired_disconnect_seconds_ago)})
                            </Text>
                          ) : null}
                        </Table.Td>
                        <Table.Td>{event.source}</Table.Td>
                        <Table.Td>
                          <Text size="sm" lineClamp={2}>
                            {event.detail}
                          </Text>
                        </Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              ) : (
                <EmptyState>No USB drop or reopen events recorded yet.</EmptyState>
              )}
            </Stack>
            <Stack gap="xs">
              <Text component="h3" fw={600}>
                Recent repeater glitches
              </Text>
              {events.length ? (
                <Table striped withTableBorder={false} verticalSpacing={4}>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>When</Table.Th>
                      <Table.Th>What</Table.Th>
                      <Table.Th>Count</Table.Th>
                      <Table.Th>Controller</Table.Th>
                      <Table.Th>Transmitter</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {events.map((event) => (
                      <Table.Tr key={`${event.at}-${event.counter}`}>
                        <Table.Td>{new Date(event.at * 1000).toLocaleTimeString()}</Table.Td>
                        <Table.Td>{GLITCH_SHORT[event.counter]}</Table.Td>
                        <Table.Td className="mor-num">{event.count}</Table.Td>
                        <Table.Td>{event.state.replace(/_/g, " ")}</Table.Td>
                        <Table.Td>{event.transmitting ? "On" : "Off"}</Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              ) : (
                <EmptyState>No repeater glitches recorded yet.</EmptyState>
              )}
            </Stack>
          </>
        ) : !failed ? (
          <Text size="sm" c="dimmed">
            Reading both radios…
          </Text>
        ) : null}
      </Stack>
    </Card>
  );
}

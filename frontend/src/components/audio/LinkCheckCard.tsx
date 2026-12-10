import { Badge, Button, Card, Checkbox, Group, SimpleGrid, Stack, Table, Text } from "@mantine/core";
import { useState } from "react";
import { copyToClipboard } from "../../clipboard";
import { notifyError, notifySuccess } from "../../config";
import { EmptyState } from "../EmptyState";
import { labeled } from "../FieldHint";
import {
  HARDWARE_CHECKS,
  linkReport,
  linkStages,
  linkVerdict,
  peakText,
  radioClock,
  seconds,
  type Stage,
  type StageState,
} from "./linkChain";
import type { LinkKeyup } from "./types";
import { useAudioDiagnostics } from "./useAudioDiagnostics";

const STAGE_COLOR: Record<StageState, string> = {
  ok: "green",
  warn: "yellow",
  bad: "red",
  blind: "gray",
  unknown: "gray",
};

function StageCard({ stage }: { stage: Stage }) {
  const blind = stage.state === "blind";
  return (
    <Card
      withBorder
      padding="sm"
      radius="md"
      data-stage={stage.key}
      data-state={stage.state}
      style={{
        borderLeft: `4px solid var(--mantine-color-${STAGE_COLOR[stage.state]}-${blind ? 7 : 6})`,
        borderStyle: blind ? "dashed" : undefined,
      }}
    >
      <Text size="xs" c="dimmed">
        {stage.title}
      </Text>
      <Text fw={600}>{stage.value}</Text>
      <Text size="xs" c="dimmed">
        {stage.detail}
      </Text>
    </Card>
  );
}

function KeyupRow({ keyup, offset }: { keyup: LinkKeyup; offset: number }) {
  const browserOffset = -new Date(keyup.started_at * 1000).getTimezoneOffset();
  return (
    <Table.Tr>
      <Table.Td className="mor-num">{keyup.id}</Table.Td>
      <Table.Td>
        {new Date(keyup.started_at * 1000).toLocaleTimeString()}
        {browserOffset !== offset ? (
          <Text size="xs" c="dimmed">
            radio clock {radioClock(keyup.started_at, offset)}
          </Text>
        ) : null}
      </Table.Td>
      <Table.Td className="mor-num">{seconds(keyup.keyed_ms)}</Table.Td>
      <Table.Td className="mor-num">{seconds(keyup.voice_ms)}</Table.Td>
      <Table.Td className="mor-num">{peakText(keyup)}</Table.Td>
      <Table.Td>
        {keyup.in_progress ? (
          <Badge color="blue" variant="light">
            Keyed now
          </Badge>
        ) : keyup.result === "voice" ? (
          <Badge color="green" variant="light">
            Voice sent
          </Badge>
        ) : (
          <Badge color="yellow" variant="light">
            No voice
          </Badge>
        )}
      </Table.Td>
    </Table.Tr>
  );
}

/** Where the audio stops between the repeater and the linked radio: what the software proves, and what needs a
 * listener. Polled about once a second while `active` (its tab is showing). Read-only. */
export function LinkCheckCard({ active }: { active: boolean }) {
  const { snapshot, previous, failed } = useAudioDiagnostics(active);
  const [checked, setChecked] = useState<ReadonlySet<string>>(new Set());

  const toggle = (key: string) =>
    setChecked((current) => {
      const next = new Set(current);
      if (!next.delete(key)) next.add(key);
      return next;
    });

  const copyReport = async () => {
    if (!snapshot) return;
    try {
      await copyToClipboard(linkReport(snapshot, checked));
      notifySuccess("Link report copied");
    } catch (error) {
      notifyError(error);
    }
  };

  const verdict = snapshot ? linkVerdict(snapshot) : null;
  const offset = snapshot?.meta.utc_offset_minutes ?? 0;

  return (
    <Card withBorder padding="lg" radius="md">
      <Stack gap="md">
        <Group justify="space-between" align="baseline">
          <Text component="h2" className="mor-card-title">
            {labeled(
              "Link check",
              <>
                When someone talks on the repeater, where does the audio stop on its way to the linked radio? The
                software can measure up to the linked radio's sound card. After that (the Digirig, the cable, the
                radio, RF, the far repeater) only a person listening can tell.
              </>,
            )}
          </Text>
          <Button size="xs" variant="default" onClick={() => void copyReport()} disabled={!snapshot}>
            Copy report
          </Button>
        </Group>
        {failed ? (
          <Text size="sm" c="red">
            Couldn't read diagnostics: {failed}
          </Text>
        ) : null}
        {snapshot && verdict ? (
          <>
            <SimpleGrid cols={{ base: 1, xs: 2, md: 6 }} spacing="xs">
              {linkStages(snapshot, previous).map((stage) => (
                <StageCard key={stage.key} stage={stage} />
              ))}
            </SimpleGrid>
            <Text size="xs" c="dimmed">
              Solid stages are measured by the software just now. Dashed stages are past the sound card: they need a
              listener.
            </Text>
            <Card withBorder padding="sm" radius="md" bg={`var(--mantine-color-${verdict.tone}-light)`}>
              <Text fw={700} data-testid="link-verdict">
                {verdict.title}
              </Text>
              <Text size="sm">{verdict.detail}</Text>
            </Card>
            <Stack gap="xs">
              <Text component="h3" fw={600}>
                {labeled(
                  "Link key-ups",
                  <>
                    Each time the linked radio's transmitter keyed. Voice counts only speech the repeater sent to the
                    link, not the link's own tone, so a key-up with nothing but tone shows no voice. The last 50 are
                    kept until the core restarts.
                  </>,
                )}
              </Text>
              {snapshot.link_keyups.length ? (
                <Table.ScrollContainer minWidth={560}>
                  <Table striped withTableBorder={false} verticalSpacing={4}>
                    <Table.Thead>
                      <Table.Tr>
                        <Table.Th>#</Table.Th>
                        <Table.Th>When</Table.Th>
                        <Table.Th>Keyed</Table.Th>
                        <Table.Th>Voice</Table.Th>
                        <Table.Th>Peak</Table.Th>
                        <Table.Th>Result</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {snapshot.link_keyups.map((keyup) => (
                        <KeyupRow key={keyup.id} keyup={keyup} offset={offset} />
                      ))}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
              ) : (
                <EmptyState>No link key-ups since the core started.</EmptyState>
              )}
            </Stack>
            <Stack gap="xs">
              <Text component="h3" fw={600}>
                Beyond the sound card
              </Text>
              <Text size="sm" c="dimmed">
                The software cannot measure these. Tick them off as you go; they go into the copied report.
              </Text>
              {HARDWARE_CHECKS.map((check) => (
                <Checkbox
                  key={check.key}
                  checked={checked.has(check.key)}
                  onChange={() => toggle(check.key)}
                  label={<Text fw={600}>{check.title}</Text>}
                  description={check.detail}
                />
              ))}
            </Stack>
          </>
        ) : !failed ? (
          <Text size="sm" c="dimmed">
            Reading the linked radio…
          </Text>
        ) : null}
      </Stack>
    </Card>
  );
}

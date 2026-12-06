import { Badge, Card, Group, Stack, Table, Text, Title } from "@mantine/core";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api";
import { ErrorCard, LoadingBlock } from "../components/StateCards";
import { Page } from "../layout/AppShell";

const REFRESH_MS = 10_000;

type MeshReading = {
  latitude?: number | null;
  longitude?: number | null;
  status_text?: string;
  at?: number;
};

type ArcMapStatus = {
  site_id?: number;
  link_state?: string;
  peers?: Array<{
    session_ready?: boolean;
    last_remote_telemetry?: MeshReading | null;
    last_remote_presence?: { online?: boolean; site_id?: number } | null;
  }>;
  meshtastic?: {
    enabled?: boolean;
    connected?: boolean;
    last_telemetry?: MeshReading | null;
  } | null;
};

function coord(value: number | null | undefined): string {
  if (value == null || Number.isNaN(value)) return "—";
  return value.toFixed(5);
}

export function ArcMap() {
  const [status, setStatus] = useState<ArcMapStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);

  const refresh = useCallback(async () => {
    try {
      const next = await api<ArcMapStatus>("/api/arc");
      if (!alive.current) return;
      setStatus(next);
      setError(null);
    } catch (err) {
      if (!alive.current) return;
      setError(err instanceof Error ? err.message : String(err));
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

  const local = status?.meshtastic?.last_telemetry ?? null;
  const peer = status?.peers?.[0];
  const remote = peer?.last_remote_telemetry ?? null;

  return (
    <Page
      title="Arc map"
      description="Peer positions from Arc telemetry (Meshtastic local + remote reports). Not APRS; not RF proof."
    >
      <Stack gap="lg">
        <Card withBorder padding="lg" radius="md" component="section" aria-label="Arc node map">
          <Stack gap="md">
            <Group justify="space-between" wrap="wrap">
              <Title order={2} className="mor-card-title" style={{ margin: 0 }}>
                Linked sites
              </Title>
              <Badge variant="light" color={status?.link_state === "keyed" ? "green" : "gray"}>
                {status?.link_state || "down"}
              </Badge>
            </Group>
            {loading && !status ? <LoadingBlock label="Loading Arc map" /> : null}
            {error && !status ? <ErrorCard title="Could not load Arc status">{error}</ErrorCard> : null}
            <Text size="sm" c="dimmed">
              Positions come from optional Meshtastic bridge readings and peer{" "}
              <Text span fw={600} inherit>
                telemetry.report
              </Text>{" "}
              messages. Missing coordinates stay list-only.
            </Text>
            <Table striped highlightOnHover withTableBorder>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Site</Table.Th>
                  <Table.Th>Latitude</Table.Th>
                  <Table.Th>Longitude</Table.Th>
                  <Table.Th>Status</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                <Table.Tr>
                  <Table.Td>Local ({status?.site_id || "unset"})</Table.Td>
                  <Table.Td>{coord(local?.latitude)}</Table.Td>
                  <Table.Td>{coord(local?.longitude)}</Table.Td>
                  <Table.Td>{local?.status_text || (status?.meshtastic?.connected ? "mesh up" : "—")}</Table.Td>
                </Table.Tr>
                <Table.Tr>
                  <Table.Td>Peer</Table.Td>
                  <Table.Td>{coord(remote?.latitude)}</Table.Td>
                  <Table.Td>{coord(remote?.longitude)}</Table.Td>
                  <Table.Td>
                    {remote?.status_text ||
                      (peer?.last_remote_presence?.online ? "presence online" : "—")}
                  </Table.Td>
                </Table.Tr>
              </Table.Tbody>
            </Table>
          </Stack>
        </Card>
      </Stack>
    </Page>
  );
}

export default ArcMap;

import {
  Badge,
  Box,
  Button,
  Card,
  Checkbox,
  Group,
  List,
  Modal,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Stepper,
  Text,
  Title,
} from "@mantine/core";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api";
import { copyToClipboard } from "../clipboard";
import type { AudioDevice, AudioScore, EngineStatus, LinkRadioLiveStatus } from "../components/audio/types";
import { notifyError, notifySuccess, useConfig } from "../config";
import { useSession } from "../session";
import {
  IDLE_LABELS,
  SIDE_NAMES,
  TROUBLESHOOT_STEPS,
  buildReport,
  classifyIdle,
  emptySide,
  fmtDb,
  median,
  rolesFromConfig,
  vanishedRoleFor,
  type KeyUp,
  type Role,
  type Side,
  type SideReadings,
  type TroubleshootSnapshot,
  type Verdict,
} from "./troubleshoot";
import "./wizard.css";

const POLL_MS = 500;
const IDLE_WINDOW = 20;
const WATCH_SECONDS = 15;

function RoleCard({ role }: { role: Role }) {
  const row = (label: string, value: string) => (
    <Group gap="xs" wrap="nowrap" align="baseline">
      <Text size="sm" c="dimmed" w={110}>
        {label}
      </Text>
      <Text size="sm" ff={label.endsWith("card") ? "monospace" : undefined} style={{ wordBreak: "break-all" }}>
        {value || "—"}
      </Text>
    </Group>
  );
  return (
    <Card withBorder padding="sm" radius="md">
      <Stack gap={4}>
        <Text fw={600}>{role.name}</Text>
        {row("Model", role.model)}
        {row("Frequency", role.frequency)}
        {row("Receive card", role.input || "System default")}
        {row("Transmit card", role.output || "System default")}
        {row("PTT", role.ptt)}
        {row("Carrier detect", role.cos)}
      </Stack>
    </Card>
  );
}

function IdleBadge({ db }: { db: number | null }) {
  const info = IDLE_LABELS[classifyIdle(db)];
  return (
    <Badge color={info.color} variant="light">
      {info.label}
    </Badge>
  );
}

export function DigirigTroubleshootWizard({ opened, onClose }: { opened: boolean; onClose: () => void }) {
  const { config } = useConfig();
  const { session } = useSession();
  const canTransmit = session?.role !== "viewer";
  const roles = useMemo(() => rolesFromConfig(config), [config]);
  const linkEnabled = roles.some((role) => role.side === "link");

  const [stepIndex, setStepIndex] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [local, setLocal] = useState<EngineStatus | null>(null);
  const [link, setLink] = useState<LinkRadioLiveStatus | null>(null);
  const [devices, setDevices] = useState<AudioDevice[]>([]);
  const [baseline, setBaseline] = useState<string[] | null>(null);
  const [vanished, setVanished] = useState<string[]>([]);
  const [usbChecked, setUsbChecked] = useState(false);
  const [rolesConfirmed, setRolesConfirmed] = useState<boolean | null>(null);
  const [unpluggedRole, setUnpluggedRole] = useState<Side>("local");
  const [idle, setIdle] = useState<Record<Side, number[]>>({ local: [], link: [] });
  const [samples, setSamples] = useState<Partial<Record<Side, AudioScore & { engine_restored?: boolean }>>>({});
  const [txTested, setTxTested] = useState<Record<Side, boolean>>({ local: false, link: false });
  const [heard, setHeard] = useState<Record<Side, boolean>>({ local: false, link: false });
  const [sideUnderTest, setSideUnderTest] = useState<Side>("local");
  const [keyUp, setKeyUp] = useState<Partial<Record<Side, KeyUp>>>({});
  const [watchUntil, setWatchUntil] = useState<number | null>(null);
  const [verdict, setVerdict] = useState<Verdict | null>(null);
  const watchRef = useRef<{ until: number | null; side: Side }>({ until: null, side: "local" });

  const current = TROUBLESHOOT_STEPS[stepIndex];

  const loadDevices = useCallback(async () => {
    const list = await api<AudioDevice[]>("/api/audio/devices");
    setDevices(list);
    return list.map((device) => device.name);
  }, []);

  useEffect(() => {
    if (!opened) return;
    setStepIndex(0);
    setError(null);
    setBaseline(null);
    setVanished([]);
    setUsbChecked(false);
    setRolesConfirmed(null);
    setIdle({ local: [], link: [] });
    setSamples({});
    setTxTested({ local: false, link: false });
    setHeard({ local: false, link: false });
    setSideUnderTest("local");
    setKeyUp({});
    setWatchUntil(null);
    setVerdict(null);
    watchRef.current = { until: null, side: "local" };
    loadDevices().catch(() => setDevices([]));
  }, [opened, loadDevices]);

  const stepId = current?.id;
  useEffect(() => {
    if (!opened) return;
    let cancelled = false;
    let timer: number | undefined;
    const poll = async () => {
      const [engine, linkNext] = await Promise.all([
        api<EngineStatus>("/api/audio/engine").catch(() => null),
        linkEnabled ? api<LinkRadioLiveStatus>("/api/link-radio").catch(() => null) : Promise.resolve(null),
      ]);
      if (cancelled) return;
      if (engine) setLocal(engine);
      if (linkNext) setLink(linkNext);
      const watch = watchRef.current;
      if (watch.until != null && Date.now() < watch.until) {
        const side = watch.side;
        setKeyUp((prev) => {
          const was = prev[side] ?? { side, maxLocal: null, maxLink: null, cos: false, peerTx: false, peerRx: false };
          const max = (a: number | null, b: number | undefined) => (b == null ? a : a == null ? b : Math.max(a, b));
          const sideCos = side === "local" ? Boolean(engine?.cos_open) : Boolean(linkNext?.receiving);
          const peerTx = side === "local" ? Boolean(linkNext?.transmitting) : Boolean(engine?.transmitting);
          return {
            ...prev,
            [side]: {
              side,
              maxLocal: max(was.maxLocal, engine?.running ? engine.rx_level_db : undefined),
              maxLink: max(was.maxLink, linkNext?.running ? linkNext.rx_level_db : undefined),
              cos: was.cos || sideCos,
              peerTx: was.peerTx || peerTx,
              peerRx: was.peerRx || (side === "local" && Boolean(linkNext?.receiving)),
            },
          };
        });
      } else if (watch.until != null) {
        watchRef.current = { ...watch, until: null };
        setWatchUntil(null);
      } else if (stepId === "idle") {
        setIdle((prev) => ({
          local: engine?.running ? [...prev.local, engine.rx_level_db].slice(-IDLE_WINDOW) : prev.local,
          link: linkNext?.running ? [...prev.link, linkNext.rx_level_db].slice(-IDLE_WINDOW) : prev.link,
        }));
      }
      if (!cancelled) timer = window.setTimeout(poll, POLL_MS);
    };
    void poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [opened, stepId, linkEnabled]);

  const snapshot = useMemo<TroubleshootSnapshot>(() => {
    const side = (name: Side): SideReadings => {
      const status = name === "local" ? local : link;
      const peer: Side = name === "local" ? "link" : "local";
      const watched = keyUp[name];
      return {
        ...emptySide(),
        running: status ? status.running : null,
        error: status?.error ?? null,
        idle_rx_db: median(idle[name]),
        sample_rms_dbfs: samples[name]?.rms_dbfs ?? null,
        keyed_rx_db: watched ? (name === "local" ? watched.maxLocal : watched.maxLink) : null,
        cos_opened: watched ? watched.cos : null,
        peer_tx: watched && (peer === "local" || linkEnabled) ? watched.peerTx : null,
        peer_receiving: watched ? watched.peerRx : null,
        heard_rf: heard[name] ? true : txTested[name] ? false : null,
      };
    };
    const localSide = side("local");
    const linkSide = side("link");
    // RF into one radio should only move its own meter, so the other side's peak during that key-up is the swap check.
    const testedKeyUp = keyUp[sideUnderTest];
    if (testedKeyUp) {
      if (sideUnderTest === "local") linkSide.keyed_rx_db = testedKeyUp.maxLink;
      else localSide.keyed_rx_db = testedKeyUp.maxLocal;
    }
    return {
      side_under_test: sideUnderTest,
      link_enabled: linkEnabled,
      roles_confirmed: rolesConfirmed,
      unplugged_role: usbChecked ? unpluggedRole : null,
      vanished_role: usbChecked ? vanishedRoleFor(vanished, roles) ?? "none" : null,
      local: localSide,
      link: linkSide,
    };
  }, [local, link, idle, samples, keyUp, heard, txTested, sideUnderTest, linkEnabled, rolesConfirmed, usbChecked, unpluggedRole, vanished, roles]);

  useEffect(() => {
    if (!opened || stepId !== "verdict") return;
    let cancelled = false;
    api<Verdict>("/api/audio/troubleshoot/verdict", { method: "POST", json: snapshot })
      .then((next) => {
        if (!cancelled) setVerdict(next);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : String(err));
      });
    return () => {
      cancelled = true;
    };
    // Ask once per visit to the verdict step; later polls must not re-ask.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, stepId]);

  const run = async (label: string, action: () => Promise<void>) => {
    setBusy(label);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const takeBaseline = () =>
    run("baseline", async () => {
      setBaseline(await loadDevices());
      setVanished([]);
      setUsbChecked(false);
    });

  const checkAgain = () =>
    run("recheck", async () => {
      const now = await loadDevices();
      setVanished((baseline ?? []).filter((name) => !now.includes(name)));
      setUsbChecked(true);
    });

  const keyTx = (side: Side) =>
    run(`ptt-${side}`, async () => {
      await api("/api/audio/test-ptt", { method: "POST", json: { side, seconds: 2 } });
      setTxTested((prev) => ({ ...prev, [side]: true }));
    });

  const testId = (side: Side) =>
    run(`id-${side}`, async () => {
      await api(`/api/audio/test-id?side=${side}`, { method: "POST" });
      setTxTested((prev) => ({ ...prev, [side]: true }));
    });

  const rawSample = (side: Side) =>
    run(`sample-${side}`, async () => {
      const body = await api<AudioScore & { engine_restored: boolean }>("/api/audio/troubleshoot/sample", {
        method: "POST",
        json: { side, seconds: 2 },
      });
      setSamples((prev) => ({ ...prev, [side]: body }));
    });

  const startWatch = () => {
    const until = Date.now() + WATCH_SECONDS * 1000;
    watchRef.current = { until, side: sideUnderTest };
    setKeyUp((prev) => ({ ...prev, [sideUnderTest]: undefined }));
    setWatchUntil(until);
  };

  const copyReport = async () => {
    try {
      await copyToClipboard(
        buildReport({ verdict, snapshot, roles, devices: devices.map((d) => d.name), vanished }),
      );
      notifySuccess("Report copied");
    } catch (err) {
      notifyError(err);
    }
  };

  const sides: Side[] = linkEnabled ? ["local", "link"] : ["local"];
  const statusFor = (side: Side) => (side === "local" ? local : link);
  const rxDb = (side: Side) => {
    const status = statusFor(side);
    return status?.running ? status.rx_level_db : null;
  };
  const watching = watchUntil != null;
  const peer: Side = sideUnderTest === "local" ? "link" : "local";
  const watched = keyUp[sideUnderTest];

  return (
    <Modal
      opened={opened}
      onClose={onClose}
      size="lg"
      title={
        <Text size="sm" c="dimmed">
          Troubleshoot link / Digirig · Step {stepIndex + 1} of {TROUBLESHOOT_STEPS.length}
        </Text>
      }
      closeOnClickOutside={false}
    >
      <Stack gap="md">
        <Stepper
          active={stepIndex}
          size="xs"
          allowNextStepsSelect={false}
          aria-label="Troubleshooter progress"
          classNames={{ stepBody: "mor-wizard-step-body" }}
        >
          {TROUBLESHOOT_STEPS.map((step, index) => (
            <Stepper.Step
              key={step.id}
              label={step.label}
              allowStepClick={false}
              aria-label={`${step.label}, ${index < stepIndex ? "done" : index === stepIndex ? "current step" : "to do"}`}
              aria-current={index === stepIndex ? "step" : undefined}
            />
          ))}
        </Stepper>
        <Title order={2} className="mor-title-plain">
          {current?.title}
        </Title>

        {stepId === "roles" ? (
          <Stack gap="md">
            <Text c="dimmed" size="sm">
              This is what MOR thinks each radio is. Walk over to the radios and check that the local radio really is
              the one on the repeater&apos;s frequency, and the linked radio is the one on the link frequency.
            </Text>
            <SimpleGrid cols={{ base: 1, sm: sides.length }}>
              {roles.map((role) => (
                <RoleCard key={role.side} role={role} />
              ))}
            </SimpleGrid>
            {!linkEnabled ? (
              <Text size="sm" c="dimmed">
                No linked radio is turned on, so only the local radio is checked.
              </Text>
            ) : null}
            <SegmentedControl
              aria-label="Do the physical radios match?"
              value={rolesConfirmed == null ? "unsure" : rolesConfirmed ? "yes" : "no"}
              onChange={(value) => setRolesConfirmed(value === "unsure" ? null : value === "yes")}
              data={[
                { value: "unsure", label: "Not checked" },
                { value: "yes", label: "Yes, they match" },
                { value: "no", label: "No, they're swapped" },
              ]}
            />
          </Stack>
        ) : null}

        {stepId === "usb" ? (
          <Stack gap="md">
            <Text c="dimmed" size="sm">
              Sound card numbers like <code>hw:3</code> move around, so the surest test is to unplug one Digirig and
              see which card disappears. That radio drops off the air until you plug it back in.
            </Text>
            <List type="ordered" size="sm" spacing={4}>
              <List.Item>With every Digirig plugged in, take a snapshot of the sound cards.</List.Item>
              <List.Item>Unplug the USB cable of one radio&apos;s Digirig, and say which radio it was.</List.Item>
              <List.Item>Check again, then plug the Digirig back in.</List.Item>
            </List>
            <Group gap="sm">
              <Button variant="default" onClick={() => void takeBaseline()} loading={busy === "baseline"}>
                Take snapshot
              </Button>
              {linkEnabled ? (
                <SegmentedControl
                  aria-label="Which radio's Digirig did you unplug?"
                  value={unpluggedRole}
                  onChange={(value) => setUnpluggedRole(value as Side)}
                  data={[
                    { value: "local", label: "Unplugged local" },
                    { value: "link", label: "Unplugged link" },
                  ]}
                />
              ) : null}
              <Button onClick={() => void checkAgain()} loading={busy === "recheck"} disabled={!baseline}>
                Check again
              </Button>
            </Group>
            {baseline ? (
              <Text size="sm" c="dimmed">
                Snapshot: {baseline.length} sound devices.
              </Text>
            ) : null}
            {usbChecked ? (
              vanished.length ? (
                <Stack gap={4}>
                  <Text size="sm">
                    Gone: <Text span ff="monospace">{vanished.join(", ")}</Text>
                  </Text>
                  <Text size="sm">
                    {(() => {
                      const role = vanishedRoleFor(vanished, roles);
                      if (role === "none") return "MOR isn't using that card for either radio.";
                      if (role === unpluggedRole) return `That's the card MOR uses for the ${SIDE_NAMES[role]}. It matches.`;
                      return `That's the card MOR uses for the ${SIDE_NAMES[role as Side]}, not the ${SIDE_NAMES[unpluggedRole]}. The roles are swapped.`;
                    })()}
                  </Text>
                </Stack>
              ) : (
                <Text size="sm">No sound card disappeared yet. Wait a few seconds after unplugging and check again.</Text>
              )
            ) : null}
          </Stack>
        ) : null}

        {stepId === "idle" ? (
          <Stack gap="md">
            <Text c="dimmed" size="sm">
              With nothing on the air, a healthy receiver input shows a little hiss, around −70 to −50 dBFS. A reading
              at −90 or lower is digital silence: nothing is wired in, or the radio&apos;s speaker output is muted or
              turned down.
            </Text>
            <SimpleGrid cols={{ base: 1, sm: sides.length }}>
              {sides.map((side) => {
                const status = statusFor(side);
                const typical = median(idle[side]);
                const sample = samples[side];
                return (
                  <Card key={side} withBorder padding="sm" radius="md">
                    <Stack gap={6}>
                      <Text fw={600}>{side === "local" ? "Local radio" : "Linked radio"}</Text>
                      <Group gap="xs">
                        <Text size="sm">Now {fmtDb(rxDb(side))}</Text>
                        <Text size="sm" c="dimmed">
                          typical {fmtDb(typical)}
                        </Text>
                      </Group>
                      <Group gap="xs">
                        <IdleBadge db={typical} />
                        {status && !status.running ? (
                          <Badge color="red" variant="light">
                            audio off
                          </Badge>
                        ) : null}
                      </Group>
                      {status?.error ? (
                        <Text size="sm" c="dimmed">
                          {status.error}
                        </Text>
                      ) : null}
                      {canTransmit ? (
                        <Button
                          variant="default"
                          size="xs"
                          onClick={() => void rawSample(side)}
                          loading={busy === `sample-${side}`}
                          disabled={busy != null}
                        >
                          Raw sample (2 s)
                        </Button>
                      ) : null}
                      {sample ? (
                        <Text size="sm">
                          Raw input: average {fmtDb(sample.rms_dbfs)}, peak {fmtDb(sample.peak_dbfs)}
                          {sample.engine_restored === false ? " · audio didn't come back on its own yet" : ""}
                        </Text>
                      ) : null}
                    </Stack>
                  </Card>
                );
              })}
            </SimpleGrid>
            {canTransmit ? (
              <Text size="xs" c="dimmed">
                A raw sample briefly stops that radio&apos;s audio and records its sound card directly, like
                <code> arecord</code>, so VOX and tone settings can&apos;t hide what&apos;s really coming in.
              </Text>
            ) : null}
          </Stack>
        ) : null}

        {stepId === "tx" ? (
          <Stack gap="md">
            <Text c="dimmed" size="sm">
              Listen on a separate radio. A transmitter that works only proves the Digirig&apos;s output and PTT: the
              receive wire is a different one.
            </Text>
            <SimpleGrid cols={{ base: 1, sm: sides.length }}>
              {sides.map((side) => {
                const status = statusFor(side);
                return (
                  <Card key={side} withBorder padding="sm" radius="md">
                    <Stack gap={6}>
                      <Group justify="space-between">
                        <Text fw={600}>{side === "local" ? "Local radio" : "Linked radio"}</Text>
                        <Badge color={status?.transmitting ? "red" : "gray"} variant="light">
                          {status?.transmitting ? "TX on" : "TX off"}
                        </Badge>
                      </Group>
                      {canTransmit ? (
                        <Group gap="xs">
                          <Button
                            size="xs"
                            variant="default"
                            onClick={() => void keyTx(side)}
                            loading={busy === `ptt-${side}`}
                            disabled={busy != null}
                          >
                            Key TX (2 s)
                          </Button>
                          <Button
                            size="xs"
                            variant="default"
                            onClick={() => void testId(side)}
                            loading={busy === `id-${side}`}
                            disabled={busy != null}
                          >
                            Test ID
                          </Button>
                        </Group>
                      ) : (
                        <Text size="sm" c="dimmed">
                          Ask an operator to run the transmit checks.
                        </Text>
                      )}
                      <Checkbox
                        label={`I heard the ${SIDE_NAMES[side]} on the air`}
                        checked={heard[side]}
                        onChange={(event) => {
                          const checked = event.currentTarget.checked;
                          setHeard((prev) => ({ ...prev, [side]: checked }));
                        }}
                      />
                    </Stack>
                  </Card>
                );
              })}
            </SimpleGrid>
          </Stack>
        ) : null}

        {stepId === "rx" ? (
          <Stack gap="md">
            {linkEnabled ? (
              <SegmentedControl
                aria-label="Radio under test"
                value={sideUnderTest}
                onChange={(value) => setSideUnderTest(value as Side)}
                disabled={watching}
                data={[
                  { value: "local", label: "Test the local radio" },
                  { value: "link", label: "Test the linked radio" },
                ]}
              />
            ) : null}
            <Text size="sm">
              From a second radio, transmit <b>into</b> the {SIDE_NAMES[sideUnderTest]} on its receive frequency for a
              few seconds. Don&apos;t press PTT on the {SIDE_NAMES[sideUnderTest]} itself: it has to be receiving.
            </Text>
            <Group gap="sm">
              <Button onClick={startWatch} disabled={watching}>
                {watching ? "Watching…" : `Start watching (${WATCH_SECONDS} s)`}
              </Button>
              {watching ? (
                <Button
                  variant="default"
                  onClick={() => {
                    watchRef.current = { ...watchRef.current, until: null };
                    setWatchUntil(null);
                  }}
                >
                  Stop
                </Button>
              ) : null}
            </Group>
            <SimpleGrid cols={{ base: 1, sm: 3 }}>
              <Box>
                <Text size="sm" c="dimmed">
                  Level now / strongest
                </Text>
                <Text size="sm">
                  {fmtDb(rxDb(sideUnderTest))} / {fmtDb(watched ? (sideUnderTest === "local" ? watched.maxLocal : watched.maxLink) : null)}
                </Text>
              </Box>
              <Box>
                <Text size="sm" c="dimmed">
                  Carrier detect
                </Text>
                <Badge color={watched?.cos ? "green" : "gray"} variant="light">
                  {watched?.cos ? "opened" : "not seen"}
                </Badge>
              </Box>
              {linkEnabled ? (
                <Box>
                  <Text size="sm" c="dimmed">
                    {peer === "local" ? "Local" : "Linked"} radio TX
                  </Text>
                  <Badge color={watched?.peerTx ? "green" : "gray"} variant="light">
                    {watched?.peerTx ? "keyed" : "not seen"}
                  </Badge>
                </Box>
              ) : null}
            </SimpleGrid>
            {watched?.peerRx && !watched.peerTx ? (
              <Text size="sm" c="dimmed">
                The linked radio was receiving at the same time, which holds its transmitter off.
              </Text>
            ) : null}
          </Stack>
        ) : null}

        {stepId === "verdict" ? (
          <Stack gap="md">
            {verdict ? (
              <>
                <Group gap="xs">
                  <Badge color={verdict.verdict === "healthy" ? "green" : verdict.verdict === "inconclusive" ? "gray" : "red"}>
                    {verdict.verdict}
                  </Badge>
                  <Text fw={600}>{verdict.title}</Text>
                </Group>
                {verdict.reasons.length ? (
                  <List size="sm" spacing={4}>
                    {verdict.reasons.map((reason) => (
                      <List.Item key={reason}>{reason}</List.Item>
                    ))}
                  </List>
                ) : null}
                <Text size="sm">
                  <b>Next:</b> {verdict.action}
                </Text>
              </>
            ) : (
              <Text size="sm" c="dimmed">
                Working out the verdict…
              </Text>
            )}
            <Group gap="sm">
              <Button variant="default" onClick={() => void copyReport()}>
                Copy report
              </Button>
            </Group>
          </Stack>
        ) : null}

        {error ? (
          <Text c="red" role="alert" size="sm">
            {error}
          </Text>
        ) : null}

        <Group justify="space-between" mt="sm">
          <Button variant="default" disabled={stepIndex === 0 || watching} onClick={() => setStepIndex((i) => Math.max(0, i - 1))}>
            Back
          </Button>
          <Button
            onClick={() => {
              setError(null);
              if (stepIndex >= TROUBLESHOOT_STEPS.length - 1) onClose();
              else setStepIndex((i) => i + 1);
            }}
            disabled={watching}
          >
            {stepIndex >= TROUBLESHOOT_STEPS.length - 1 ? "Done" : "Next"}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

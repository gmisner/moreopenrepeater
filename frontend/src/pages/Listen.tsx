import { Anchor, Button, Card, Stack, Text, Title } from "@mantine/core";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { usePublicListen } from "../audio/publicListen";
import { BrandMark } from "../layout/BrandMark";
import { PhoneTabBar } from "../layout/PhoneTabBar";
import "../layout/shell.css";

type PublicStatus = {
  callsign?: string;
  text?: string;
  on_air?: boolean;
  receiving?: boolean;
  unavailable?: boolean;
  net?: string | null;
  audio?: boolean;
  username?: string | null;
  listeners?: number;
  max_listeners?: number;
};

const POLL_MS = 2000;

export function Listen() {
  const [status, setStatus] = useState<PublicStatus | null>(null);
  const { listening, note, start, stop } = usePublicListen();

  useEffect(() => {
    let cancelled = false;
    const poll = async () => {
      try {
        const response = await fetch("/api/public/status", { cache: "no-store" });
        if (response.status === 401) {
          location.replace("/login?next=/listen");
          return;
        }
        if (response.status === 404) {
          if (!cancelled) setStatus({ text: "This page is turned off." });
          return;
        }
        if (!cancelled) setStatus(await response.json());
      } catch {
        if (!cancelled) setStatus({ text: "Can't reach the repeater." });
      }
    };
    void poll();
    const timer = window.setInterval(() => void poll(), POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      // Intentionally do not stop listening here — the session lives in PublicListenProvider
      // so phone tab / dashboard navigation keeps the stream.
    };
  }, []);

  useEffect(() => {
    if (status?.callsign) document.title = `${status.callsign} · Listen live`;
  }, [status?.callsign]);

  const stateLabel = !status
    ? "…"
    : status.unavailable
      ? "Can't tell right now"
      : status.on_air
        ? status.receiving
          ? "Someone's talking"
          : "On the air"
        : status.text?.includes("turned off") || status.text?.includes("Can't reach")
          ? status.text
          : "Quiet";

  return (
    <div className="mor-listen-page">
      <Stack
        mih="100%"
        align="center"
        justify="center"
        p="md"
        style={{
          paddingTop: "max(1rem, env(safe-area-inset-top, 0px))",
          paddingBottom: "max(1rem, env(safe-area-inset-bottom, 0px))",
        }}
      >
        <Card withBorder padding="xl" radius="lg" w="100%" maw={420}>
          <Stack gap="md">
            <BrandMark size={32} />
            <div>
              <Title order={1}>{status?.callsign || "Repeater"}</Title>
              {status?.text && !status.text.includes("turned off") && !status.text.includes("Can't reach") ? (
                <Text c="dimmed">{status.text}</Text>
              ) : null}
            </div>
            <Title order={2} className="mor-title-plain" c={status?.on_air ? "green" : "dimmed"}>
              {stateLabel}
            </Title>
            {status?.net ? <Text c="dimmed">{status.net} is in session.</Text> : null}
            {status?.audio ? (
              <Stack gap="xs">
                <Button
                  onClick={() => (listening ? stop() : void start())}
                  variant={listening ? "light" : "filled"}
                  color="accent"
                >
                  {listening ? "Stop" : "Listen"}
                </Button>
                <Text size="sm" c="dimmed">
                  {note ||
                    (status.listeners != null &&
                    status.max_listeners != null &&
                    status.listeners >= status.max_listeners
                      ? "Every listening spot is taken right now. Try again in a while."
                      : "")}
                </Text>
                {listening ? (
                  <Text size="sm" c="dimmed">
                    Stays on if you switch tabs in this app. Tap Stop to hang up the stream.
                  </Text>
                ) : null}
              </Stack>
            ) : null}
            {status?.username ? (
              <Text size="sm" c="dimmed">
                Signed in as {status.username}
              </Text>
            ) : null}
            <Text size="sm" c="dimmed">
              Listen only — this page never keys the transmitter.
            </Text>
            <Anchor component={Link} to="/dashboard" size="sm">
              Back to dashboard
            </Anchor>
          </Stack>
        </Card>
      </Stack>
      <footer className="mor-listen-tabbar" aria-label="Operator tabs">
        <PhoneTabBar />
      </footer>
    </div>
  );
}

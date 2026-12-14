import { MantineProvider } from "@mantine/core";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@mantine/notifications", () => ({ notifications: { show: vi.fn() } }));
vi.mock("../../api", () => ({ api: vi.fn() }));
vi.mock("../../clipboard", () => ({ copyToClipboard: vi.fn().mockResolvedValue(undefined) }));

import { api } from "../../api";
import { copyToClipboard } from "../../clipboard";
import { LinkCheckCard } from "./LinkCheckCard";
import { linkStages, linkVerdict, radioClock } from "./linkChain";
import type { AudioDiagnostics, LinkKeyup } from "./types";

const DIRECTION = {
  waiting_blocks: 0,
  overwritten_blocks: 0,
  moved_blocks: 350,
  last_moved_seconds_ago: 660,
  queued_ms: 0,
  dropped_ms: 0,
  played_ms: 7000,
};
const COUNTERS = { dropped_input_blocks: 0, starved_output_blocks: 0, input_overflows: 0, output_underflows: 0 };

function keyup(overrides: Partial<LinkKeyup> = {}): LinkKeyup {
  return {
    id: 15,
    started_at: 1_700_000_000,
    keyed_ms: 8200,
    voice_ms: 7000,
    peak_db: -2.7,
    in_progress: false,
    result: "voice",
    ...overrides,
  };
}

function snapshot(keyups: LinkKeyup[], link: Partial<AudioDiagnostics["linked_radio"]> = {}): AudioDiagnostics {
  const side = {
    available: true,
    enabled: true,
    running: true,
    error: null,
    sample_rate: 16000,
    device_sample_rate: 16000,
    rx_level_db: -60,
    transmitting: false,
    ...COUNTERS,
  };
  return {
    version: 1,
    generated_at: 1_700_000_000,
    repeater: {
      ...side,
      cos_open: false,
      controller_state: "idle",
      require_ctcss_hz: null,
      ctcss_tone_strength: null,
      retry_in_seconds: null,
      lost_for_seconds: null,
      stream_restarts: 0,
      glitch_events: [],
    },
    linked_radio: {
      ...side,
      receiving: false,
      stream_restarted_seconds_ago: null,
      stream_restarts: 0,
      ptt_keyed_count: 15,
      ptt_last_keyed_seconds_ago: 660,
      ...link,
    },
    crossing: {
      repeater_to_link: { ...DIRECTION },
      link_to_repeater: { ...DIRECTION },
    },
    link_keyups: keyups,
    meta: { live_audio_enabled: true, link_radio_enabled: true, hints: [], utc_offset_minutes: -300 },
  };
}

function renderCard() {
  return render(
    <MantineProvider>
      <LinkCheckCard active />
    </MantineProvider>,
  );
}

describe("LinkCheckCard", () => {
  beforeEach(() => {
    vi.mocked(api).mockReset();
    vi.mocked(copyToClipboard).mockClear();
  });

  it("says the software got the voice to the sound card, and that the rest needs a listener", async () => {
    vi.mocked(api).mockResolvedValue(snapshot([keyup()]));
    renderCard();

    expect(await screen.findByTestId("link-verdict")).toHaveTextContent("sent your voice to the link's sound card");
    expect(screen.getByText("7.0 s crossed")).toBeInTheDocument();
    for (const key of ["digirig", "radio", "far"]) {
      expect(document.querySelector(`[data-stage="${key}"]`)).toHaveAttribute("data-state", "blind");
    }
    expect(document.querySelector('[data-stage="card"]')).toHaveAttribute("data-state", "ok");
    expect(api).toHaveBeenCalledWith("/api/audio/diagnostics");
  });

  it("does not call a tone-only key-up a success", async () => {
    vi.mocked(api).mockResolvedValue(snapshot([keyup({ voice_ms: 0, peak_db: -120, result: "no_voice" })]));
    renderCard();

    expect(await screen.findByTestId("link-verdict")).toHaveTextContent("carried no voice");
    expect(document.querySelector('[data-stage="bridge"]')).toHaveAttribute("data-state", "warn");
    expect(screen.getAllByText("No voice").length).toBeGreaterThan(0);
  });

  it("waits for a first key-up instead of guessing", async () => {
    vi.mocked(api).mockResolvedValue(snapshot([]));
    renderCard();

    expect(await screen.findByTestId("link-verdict")).toHaveTextContent("has not keyed yet");
    expect(screen.getByText("No link key-ups since the core started.")).toBeInTheDocument();
  });

  it("flags late blocks on the bridge only when they went up since the last reading", () => {
    const before = snapshot([keyup()]);
    before.crossing!.repeater_to_link.overwritten_blocks = 4; // already there at startup: not a new problem
    const same = snapshot([keyup()]);
    same.crossing!.repeater_to_link.overwritten_blocks = 4;
    const worse = snapshot([keyup()]);
    worse.crossing!.repeater_to_link.overwritten_blocks = 7;

    const bridge = (now: AudioDiagnostics, then: AudioDiagnostics | null) =>
      linkStages(now, then).find((stage) => stage.key === "bridge")!;
    expect(bridge(same, null).state).toBe("ok");
    expect(bridge(same, before).state).toBe("ok");
    expect(bridge(worse, before).state).toBe("warn");
    expect(bridge(worse, before).value).toBe("7.0 s crossed");
  });

  it("does not warn about the sound card for the few starved blocks every start has, only for new ones", () => {
    const startup = snapshot([keyup()], { starved_output_blocks: 3, output_underflows: 1 });
    const grew = snapshot([keyup()], { starved_output_blocks: 5, output_underflows: 1 });
    const card = (now: AudioDiagnostics, then: AudioDiagnostics | null) =>
      linkStages(now, then).find((stage) => stage.key === "card")!;
    expect(card(startup, null).state).toBe("ok");
    expect(card(startup, startup).state).toBe("ok");
    expect(card(grew, startup).state).toBe("warn");
  });

  it("copies a report with the key-ups and what the person ticked off", async () => {
    vi.mocked(api).mockResolvedValue(snapshot([keyup()]));
    renderCard();
    await screen.findByTestId("link-verdict");

    await userEvent.click(screen.getByRole("checkbox", { name: /Second radio test/ }));
    await userEvent.click(screen.getByRole("button", { name: "Copy report" }));

    const report = vi.mocked(copyToClipboard).mock.calls[0][0];
    expect(report).toContain("#15");
    expect(report).toContain("voice 7.0 s, peak -2.7 dB, voice sent");
    expect(report).toContain("[x] Second radio test");
    expect(report).toContain("[ ] Hand-key test");
    expect(report).toContain("Digirig and cable: Not measurable");
  });

  it("says the link is down when its audio is not running", () => {
    const verdict = linkVerdict(snapshot([keyup()], { running: false, error: "card 3 is gone" }));
    expect(verdict.tone).toBe("red");
    expect(verdict.detail).toBe("card 3 is gone");
  });

  it("shows the radio's clock beside a time in another zone", async () => {
    const data = snapshot([keyup()]);
    data.meta.utc_offset_minutes = 14 * 60 + 30; // not any zone the test machine is in
    vi.mocked(api).mockResolvedValue(data);
    renderCard();

    const row = (await screen.findByText("15")).closest("tr") as HTMLElement;
    expect(within(row).getByText(/radio clock/)).toBeInTheDocument();
  });
});

describe("radioClock", () => {
  it("reads the time on the radio's own clock with its zone", () => {
    // 2023-11-14 22:13:20 UTC
    expect(radioClock(1_700_000_000, -300)).toBe("17:13 (UTC-5)");
    expect(radioClock(1_700_000_000, 0)).toBe("22:13 (UTC+0)");
    expect(radioClock(1_700_000_000, 330)).toBe("03:43 (UTC+5:30)");
  });
});

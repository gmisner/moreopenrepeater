import { MantineProvider } from "@mantine/core";
import { act, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@mantine/notifications", () => ({ notifications: { show: vi.fn() } }));
vi.mock("../../api", () => ({ api: vi.fn() }));
vi.mock("../../clipboard", () => ({ copyToClipboard: vi.fn().mockResolvedValue(undefined) }));

import { api } from "../../api";
import { copyToClipboard } from "../../clipboard";
import { AudioDiagnosticsCard, DIAGNOSTICS_POLL_MS } from "./AudioDiagnosticsCard";
import type { AudioDiagnostics } from "./types";

const COUNTERS = { dropped_input_blocks: 0, starved_output_blocks: 0, input_overflows: 0, output_underflows: 0 };

function snapshot(linkOverflows: number): AudioDiagnostics {
  return {
    version: 1,
    generated_at: 1_700_000_000,
    repeater: {
      available: true,
      enabled: true,
      running: true,
      error: null,
      sample_rate: 16000,
      device_sample_rate: 48000,
      rx_level_db: -62,
      transmitting: false,
      cos_open: false,
      controller_state: "idle",
      retry_in_seconds: null,
      lost_for_seconds: null,
      stream_restarts: 0,
      ...COUNTERS,
      starved_output_blocks: 2,
      glitch_events: [
        {
          at: 1_700_000_000,
          last_at: 1_700_000_000,
          counter: "starved_output_blocks",
          count: 2,
          state: "courtesy_tone",
          transmitting: true,
        },
      ],
    },
    linked_radio: {
      available: true,
      enabled: true,
      running: true,
      error: null,
      sample_rate: 16000,
      device_sample_rate: 16000,
      rx_level_db: -18,
      transmitting: true,
      receiving: false,
      stream_restarted_seconds_ago: null,
      stream_restarts: 2,
      ptt_keyed_count: 4,
      ptt_last_keyed_seconds_ago: 30,
      ...COUNTERS,
      input_overflows: linkOverflows,
    },
    crossing: {
      repeater_to_link: {
        waiting_blocks: 1,
        overwritten_blocks: 0,
        moved_blocks: 400,
        last_moved_seconds_ago: 12,
        queued_ms: 0,
        dropped_ms: 0,
        played_ms: 8000,
      },
      link_to_repeater: {
        waiting_blocks: 0,
        overwritten_blocks: 3,
        moved_blocks: 0,
        last_moved_seconds_ago: null,
        queued_ms: 40,
        dropped_ms: 0,
        played_ms: 0,
      },
    },
    link_keyups: [],
    meta: { live_audio_enabled: true, link_radio_enabled: true, hints: [], mapped_devices: [], utc_offset_minutes: 0 },
  };
}

function renderCard(active = true) {
  return render(
    <MantineProvider>
      <AudioDiagnosticsCard active={active} />
    </MantineProvider>,
  );
}

describe("AudioDiagnosticsCard", () => {
  beforeEach(() => {
    vi.mocked(api).mockReset();
    vi.mocked(copyToClipboard).mockClear();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows both radios side by side with the repeater's glitches and the crossing", async () => {
    vi.mocked(api).mockResolvedValue(snapshot(0));
    renderCard();

    const repeater = (await screen.findByRole("heading", { name: "Repeater" })).closest(".mantine-Card-root");
    const link = screen.getByRole("heading", { name: "Linked radio" }).closest(".mantine-Card-root");
    expect(within(repeater as HTMLElement).getByText("-62 dB")).toBeInTheDocument();
    expect(within(repeater as HTMLElement).getByText("device 48 kHz → 16 kHz")).toBeInTheDocument();
    expect(within(link as HTMLElement).getByText("-18 dB")).toBeInTheDocument();
    expect(within(link as HTMLElement).getByText("Transmitting")).toBeInTheDocument();
    expect(screen.getByText("courtesy tone")).toBeInTheDocument();
    expect(screen.getByText("Linked radio → repeater")).toBeInTheDocument();
    expect(api).toHaveBeenCalledWith("/api/audio/diagnostics");
  });

  it("shows how much audio crossed, the link's key-ups and the audio restarts", async () => {
    vi.mocked(api).mockResolvedValue(snapshot(0));
    renderCard();

    const link = (await screen.findByRole("heading", { name: "Linked radio" })).closest(".mantine-Card-root");
    expect(within(link as HTMLElement).getByText("Times keyed since the core started")).toBeInTheDocument();
    expect(within(link as HTMLElement).getByText("4")).toBeInTheDocument();
    expect(within(link as HTMLElement).getByText("last 30 s ago")).toBeInTheDocument();
    expect(within(link as HTMLElement).getByText("2")).toBeInTheDocument(); // audio restarts
    const repeater = screen.getByRole("heading", { name: "Repeater" }).closest(".mantine-Card-root");
    expect(within(repeater as HTMLElement).queryByText("Times keyed since the core started")).toBeNull();
    expect(screen.getByText("400 (last 12 s ago)")).toBeInTheDocument();
    expect(screen.getByText("none yet")).toBeInTheDocument();
    expect(screen.getByText("8000 ms")).toBeInTheDocument();
  });

  it("marks counters that went up since the last reading", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.mocked(api).mockResolvedValueOnce(snapshot(1)).mockResolvedValue(snapshot(4));
    renderCard();
    await screen.findByRole("heading", { name: "Linked radio" });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(DIAGNOSTICS_POLL_MS);
    });
    expect(await screen.findByText("+3 now")).toBeInTheDocument();
  });

  it("copies the latest snapshot as JSON", async () => {
    vi.mocked(api).mockResolvedValue(snapshot(0));
    renderCard();
    await screen.findByRole("heading", { name: "Repeater" });
    await userEvent.click(screen.getByRole("button", { name: "Copy JSON" }));
    const copied = JSON.parse(vi.mocked(copyToClipboard).mock.calls[0][0]);
    expect(copied.linked_radio.rx_level_db).toBe(-18);
  });

  it("does not poll while its tab is hidden", () => {
    vi.mocked(api).mockResolvedValue(snapshot(0));
    renderCard(false);
    expect(api).not.toHaveBeenCalled();
  });

  it("warns when a mapped USB device node is gone", async () => {
    const missing = snapshot(0);
    missing.meta.mapped_devices = [{ role: "repeater_ptt", path: "/dev/moreopenrepeater-ptt", present: false }];
    missing.meta.hints = [
      "The repeater's PTT interface was mapped at /dev/moreopenrepeater-ptt, but that device node is not there now",
    ];
    vi.mocked(api).mockResolvedValue(missing);
    renderCard();
    expect(await screen.findByText("Mapped USB device missing")).toBeInTheDocument();
    expect(screen.getByText(/device node is not there now/)).toBeInTheDocument();
  });
});

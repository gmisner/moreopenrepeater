import { MantineProvider } from "@mantine/core";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PublicListenProvider } from "../audio/publicListen";
import { Listen } from "./Listen";

function renderListen() {
  return render(
    <MantineProvider env="test">
      <PublicListenProvider>
        <MemoryRouter initialEntries={["/listen"]}>
          <Listen />
        </MemoryRouter>
      </PublicListenProvider>
    </MantineProvider>,
  );
}

class FakeAudioContext {
  currentTime = 0;
  sampleRate = 16000;
  state = "running";
  resume = vi.fn().mockResolvedValue(undefined);
  suspend = vi.fn().mockResolvedValue(undefined);
  close = vi.fn().mockResolvedValue(undefined);
  createBuffer = vi.fn((_channels: number, length: number, sampleRate: number) => ({
    getChannelData: () => new Float32Array(length),
    duration: length / sampleRate,
  }));
  createBufferSource = vi.fn(() => ({
    buffer: null,
    connect: vi.fn(),
    start: vi.fn(),
  }));
  destination = {};
  constructor(options?: { sampleRate?: number }) {
    if (options?.sampleRate) this.sampleRate = options.sampleRate;
  }
}

class FakeWebSocket {
  static OPEN = 1;
  binaryType = "";
  onopen: ((ev?: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onerror: ((ev?: Event) => void) | null = null;
  onclose: ((ev?: CloseEvent) => void) | null = null;
  close = vi.fn();
  url: string;
  constructor(url: string) {
    this.url = url;
    queueMicrotask(() => this.onopen?.(new Event("open")));
  }
}

describe("Listen", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        status: 200,
        json: async () => ({
          callsign: "W1AW",
          text: "Club repeater",
          on_air: false,
          audio: true,
          listeners: 0,
          max_listeners: 5,
        }),
      }),
    );
    vi.stubGlobal("AudioContext", FakeAudioContext);
    vi.stubGlobal("WebSocket", FakeWebSocket);
  });

  it("shows listen-only safety copy and a path back to the dashboard", async () => {
    renderListen();

    await waitFor(() => expect(screen.getByText("W1AW")).toBeInTheDocument());
    expect(screen.getByText(/Listen only — this page never keys the transmitter/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to dashboard/i })).toHaveAttribute(
      "href",
      "/dashboard",
    );
    expect(screen.getByRole("contentinfo", { name: /Operator tabs/i })).toBeInTheDocument();
  });

  it("clears Connecting once the audio websocket opens", async () => {
    const user = userEvent.setup();
    renderListen();

    // Main control (not the phone tab labelled Listen).
    const start = () => screen.getAllByRole("button", { name: /^Listen$/i })[0]!;
    await waitFor(() => expect(start()).toBeInTheDocument());
    await user.click(start());
    await waitFor(() =>
      expect(
        screen.getByText(/Connected\. You'll hear audio when the repeater transmits/i),
      ).toBeInTheDocument(),
    );
  });
});

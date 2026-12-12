import { MantineProvider } from "@mantine/core";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { PublicListenProvider, usePublicListen } from "./publicListen";

class FakeAudioContext {
  currentTime = 0;
  sampleRate = 48000;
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
}

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  binaryType = "";
  onopen: ((ev?: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onerror: ((ev?: Event) => void) | null = null;
  onclose: ((ev?: CloseEvent) => void) | null = null;
  close = vi.fn();
  url: string;
  constructor(url: string) {
    this.url = url;
    FakeWebSocket.instances.push(this);
    queueMicrotask(() => this.onopen?.(new Event("open")));
  }
}

function ListenControls() {
  const { listening, note, start, stop } = usePublicListen();
  return (
    <div>
      <h1>Listen page</h1>
      <button type="button" onClick={() => (listening ? stop() : void start())}>
        {listening ? "Stop" : "Listen"}
      </button>
      <p>{note}</p>
    </div>
  );
}

function OtherPage() {
  const { listening, note } = usePublicListen();
  return (
    <div>
      <h1>Other page</h1>
      <p data-testid="still">{listening ? "still-listening" : "stopped"}</p>
      <p>{note}</p>
    </div>
  );
}

function Shell() {
  const [page, setPage] = useState<"listen" | "other">("listen");
  return (
    <PublicListenProvider>
      <button type="button" onClick={() => setPage("other")}>
        Go dashboard
      </button>
      <button type="button" onClick={() => setPage("listen")}>
        Go listen
      </button>
      {page === "listen" ? <ListenControls /> : <OtherPage />}
    </PublicListenProvider>
  );
}

describe("PublicListenProvider", () => {
  beforeEach(() => {
    FakeWebSocket.instances = [];
    vi.stubGlobal("AudioContext", FakeAudioContext);
    vi.stubGlobal("WebSocket", FakeWebSocket);
  });

  it("keeps the stream when leaving the listen page for another route", async () => {
    const user = userEvent.setup();
    render(
      <MantineProvider env="test">
        <Shell />
      </MantineProvider>,
    );

    await user.click(screen.getByRole("button", { name: /^Listen$/i }));
    await waitFor(() =>
      expect(screen.getByText(/Connected\. You'll hear audio when the repeater transmits/i)).toBeInTheDocument(),
    );
    expect(FakeWebSocket.instances).toHaveLength(1);
    expect(FakeWebSocket.instances[0]!.close).not.toHaveBeenCalled();

    await user.click(screen.getByRole("button", { name: /Go dashboard/i }));
    expect(screen.getByRole("heading", { name: /Other page/i })).toBeInTheDocument();
    expect(screen.getByTestId("still")).toHaveTextContent("still-listening");
    expect(FakeWebSocket.instances[0]!.close).not.toHaveBeenCalled();
    expect(FakeWebSocket.instances).toHaveLength(1);
  });
});

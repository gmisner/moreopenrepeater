import { MantineProvider } from "@mantine/core";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ConfigContext, type Config } from "../config";

vi.mock("@mantine/notifications", () => ({
  notifications: {
    show: vi.fn(),
  },
}));

vi.mock("../api", () => ({
  api: vi.fn(),
  ApiError: class ApiError extends Error {
    status: number;
    constructor(status: number, message: string) {
      super(message);
      this.status = status;
    }
  },
}));

import { api } from "../api";
import { Arc } from "./Arc";

const STATUS = {
  enabled: true,
  active: true,
  site_id: 1,
  spike_loopback: false,
  peer_host: "10.0.0.2",
  peer_port: 4497,
  listen_port: 4497,
  noise_initiator: true,
  relay_enabled: false,
  relay_listen_port: 0,
  outbound_relay_host: "",
  outbound_relay_port: 0,
  peer_site_id: 0,
  via_outbound_relay: false,
  tx_codec: "opus_nb",
  link_state: "down",
  node_id: "arc",
  started: true,
  blocked_reason: null,
  peers: [],
  transport: { listening: true },
  relay: null,
};

function renderArc(config: Config | null, save: (patch: Config) => Promise<Config> = vi.fn()) {
  return render(
    <MantineProvider>
      <ConfigContext.Provider
        value={{
          config,
          loading: false,
          refresh: vi.fn(),
          save,
        }}
      >
        <Arc />
      </ConfigContext.Provider>
    </MantineProvider>,
  );
}

describe("Arc", () => {
  beforeEach(() => {
    vi.mocked(api).mockReset();
    vi.mocked(api).mockResolvedValue(STATUS);
  });

  it("shows live status from GET /api/arc", async () => {
    renderArc({ arc_enabled: true });
    await waitFor(() => expect(screen.getByText("Listening")).toBeInTheDocument());
    expect(api).toHaveBeenCalledWith("/api/arc");
    expect(screen.getByText(/Waiting for a peer session/i)).toBeInTheDocument();
  });

  it("saves enable and peer settings through config", async () => {
    const save = vi.fn().mockResolvedValue({ arc_enabled: true, arc_peer_host: "10.0.0.2" });
    const user = userEvent.setup();
    renderArc({ arc_enabled: false, arc_peer_host: "" }, save);

    await waitFor(() => expect(screen.getByLabelText(/Enable Arc peer linking/i)).toBeInTheDocument());
    await user.click(screen.getByLabelText(/Enable Arc peer linking/i));
    await user.type(screen.getByRole("textbox", { name: /Peer host/i }), "10.0.0.2");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(save).toHaveBeenCalled());
    const patch = save.mock.calls[0][0] as Config;
    expect(patch.arc_enabled).toBe(true);
    expect(patch.arc_peer_host).toBe("10.0.0.2");
  });

  it("surfaces refuse reason for GMRS-style services", async () => {
    vi.mocked(api).mockResolvedValue({
      ...STATUS,
      enabled: true,
      active: false,
      started: false,
      blocked_reason: "gmrs_wireline_forbidden",
      link_state: "down",
      transport: null,
      peers: [],
    });
    renderArc({ arc_enabled: true, gmrs_mode: true });
    await waitFor(() => expect(screen.getByText("Refused")).toBeInTheDocument());
    expect(screen.getByText(/GMRS mode refuses Arc voice interconnect/i)).toBeInTheDocument();
    expect(screen.getByText(/Part 95 \/ GMRS services cannot use peer voice linking/i)).toBeInTheDocument();
  });
});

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
  meshtastic: {
    enabled: false,
    phase: 3,
    transport: "tcp",
    host: "",
    port: 4403,
    serial_port: "",
    configured: false,
    connected: false,
    hardware_open: false,
    meshtastic_package: false,
    last_telemetry: null,
    error: null,
    note: "Phase 3: local status + rate-limited Arc telemetry.report when peer session is up.",
  },
};

function renderArc(config: Config | null, save: (patch: Config) => Promise<Config> = vi.fn()) {
  return render(
    <MantineProvider env="test">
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

  it("saves enable and peer table through config", async () => {
    const save = vi.fn().mockResolvedValue({
      arc_enabled: true,
      arc_peer_host: "10.0.0.2",
      arc_peers: [{ host: "10.0.0.2", port: 4497, site_id: 0, static_pubkey: "", label: "", enabled: true }],
    });
    const user = userEvent.setup();
    renderArc({ arc_enabled: false, arc_peer_host: "", arc_peers: [] }, save);

    await waitFor(() => expect(screen.getByLabelText(/Enable Arc peer linking/i)).toBeInTheDocument());
    await user.click(screen.getByLabelText(/Enable Arc peer linking/i));
    await user.click(screen.getByRole("button", { name: /Add peer/i }));
    await user.type(screen.getByPlaceholderText(/host or IP/i), "10.0.0.2");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(save).toHaveBeenCalled());
    const patch = save.mock.calls[0][0] as Config;
    expect(patch.arc_enabled).toBe(true);
    expect(patch.arc_peer_host).toBe("10.0.0.2");
    expect(Array.isArray(patch.arc_peers)).toBe(true);
    expect((patch.arc_peers as Array<{ host: string }>)[0].host).toBe("10.0.0.2");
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

  it("shows local and remote Meshtastic telemetry", async () => {
    vi.mocked(api).mockResolvedValue({
      ...STATUS,
      meshtastic: {
        ...STATUS.meshtastic,
        enabled: true,
        configured: true,
        connected: true,
        hardware_open: true,
        meshtastic_package: true,
        host: "10.0.0.9",
        last_telemetry: {
          battery_level: 88,
          voltage: 4.1,
          latitude: 33.45,
          longitude: -112.07,
          status_text: "Site Alpha",
          at: Date.now() / 1000,
        },
      },
      peers: [
        {
          node_id: "arc",
          session_ready: true,
          peer_host: "10.0.0.2",
          peer_port: 4497,
          telemetry_emitted: 2,
          telemetry_dropped: 0,
          last_remote_telemetry: {
            method: "telemetry.report",
            status_text: "Site Bravo",
            from_site: "site_peer",
            latitude: 33.5,
            longitude: -112.1,
            readings: [{ name: "battery_pct", value: 71, unit: "%" }],
            at: Date.now() / 1000,
          },
        },
      ],
    });
    renderArc({
      arc_enabled: true,
      arc_meshtastic_enabled: true,
      arc_meshtastic_host: "10.0.0.9",
    });

    await waitFor(() => expect(screen.getByText("Connected")).toBeInTheDocument());
    expect(screen.getByText("Meshtastic telemetry")).toBeInTheDocument();
    expect(screen.getByText("10.0.0.9:4403")).toBeInTheDocument();
    expect(screen.getByText("88 %")).toBeInTheDocument();
    expect(screen.getByText(/Site Alpha/)).toBeInTheDocument();
    expect(screen.getByText("71 %")).toBeInTheDocument();
    expect(screen.getByText(/From site_peer/i)).toBeInTheDocument();
    expect(screen.getByText("2 / 0")).toBeInTheDocument();
  });

  it("keeps essentials visible and advanced fields collapsed", async () => {
    renderArc({ arc_enabled: false, arc_peers: [] });
    await waitFor(() =>
      expect(screen.getByLabelText(/Enable Arc peer linking/i)).toBeInTheDocument(),
    );
    expect(screen.getByRole("textbox", { name: /^Site ID/i })).toBeInTheDocument();
    expect(screen.getByRole("textbox", { name: /^Listen port/i })).toBeInTheDocument();
    expect(screen.getByText(/No peers yet/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Security$/i })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Optional bridges$/i })).toBeInTheDocument();
    // Live Meshtastic card stays hidden until the bridge is enabled.
    expect(screen.queryByText("Meshtastic telemetry")).not.toBeInTheDocument();
    // Accordion panels stay in the DOM; controls start collapsed (not expanded).
    expect(screen.getByRole("button", { name: /^Optional bridges$/i })).toHaveAttribute(
      "aria-expanded",
      "false",
    );
  });

  it("saves Meshtastic bridge settings", async () => {
    const save = vi.fn().mockResolvedValue({
      arc_meshtastic_enabled: true,
      arc_meshtastic_host: "10.0.0.9",
    });
    const user = userEvent.setup();
    renderArc(
      {
        arc_meshtastic_enabled: false,
        arc_meshtastic_host: "",
        arc_meshtastic_port: 4403,
        arc_meshtastic_transport: "tcp",
      },
      save,
    );

    await waitFor(() =>
      expect(screen.getByText(/^Optional bridges$/i)).toBeInTheDocument(),
    );
    await user.click(screen.getByText(/^Optional bridges$/i));
    await waitFor(() =>
      expect(screen.getByLabelText(/Enable Meshtastic telemetry bridge/i)).toBeInTheDocument(),
    );
    await user.click(screen.getByLabelText(/Enable Meshtastic telemetry bridge/i));
    await user.type(screen.getByRole("textbox", { name: /TCP host/i }), "10.0.0.9");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(save).toHaveBeenCalled());
    const patch = save.mock.calls[0][0] as Config;
    expect(patch.arc_meshtastic_enabled).toBe(true);
    expect(patch.arc_meshtastic_host).toBe("10.0.0.9");
  });

  it("shows AllStar gateway live card and Optional bridges status", async () => {
    vi.mocked(api).mockResolvedValue({
      ...STATUS,
      allstar_gateway: {
        enabled: true,
        phase: 6,
        wired: false,
        wanted: true,
        refused: null,
        running: false,
        arc_keyed: false,
        usrp_keyed: false,
        link_audio: "dedicated",
        note: "Phase 6: USRP lab + optional AMI + dedicated LinkAudio.",
        ami: { enabled: false, attached: false },
      },
    });
    const user = userEvent.setup();
    renderArc({ arc_allstar_gateway_enabled: true });
    const card = await screen.findByRole("region", { name: /AllStar gateway/i });
    expect(card).toHaveTextContent("Idle");
    expect(card).toHaveTextContent("stopped");
    expect(card).toHaveTextContent("Arc down · USRP down");
    await waitFor(() => expect(screen.getByText(/^Optional bridges$/i)).toBeInTheDocument());
    await user.click(screen.getByText(/^Optional bridges$/i));
    await waitFor(() =>
      expect(screen.getByLabelText(/Enable Arc↔AllStar gateway/i)).toBeInTheDocument(),
    );
    expect(screen.getByText(/Phase 6 · lab stopped · AMI mirror off/i)).toBeInTheDocument();
  });

  it("shows DMR and EchoLink gateway status under Optional bridges", async () => {
    vi.mocked(api).mockResolvedValue({
      ...STATUS,
      dmr_gateway: {
        enabled: true,
        phase: 6,
        wired: false,
        wanted: true,
        refused: null,
        running: false,
        profile: "openarc.dmr.v0",
        link_audio: "dedicated",
        link: { enabled: false, attached: false },
        note: "Phase 6",
      },
      echolink_gateway: {
        enabled: true,
        phase: 6,
        wired: false,
        wanted: true,
        refused: null,
        running: false,
        profile: "openarc.echolink.v0",
        link_audio: "dedicated",
        via: "asl_chan_echolink",
        link: { enabled: false, attached: false },
        note: "Phase 6",
      },
    });
    const user = userEvent.setup();
    renderArc({ arc_dmr_gateway_enabled: true, arc_echolink_gateway_enabled: true });
    expect(await screen.findByRole("region", { name: /DMR gateway/i })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: /EchoLink gateway/i })).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/^Optional bridges$/i)).toBeInTheDocument());
    await user.click(screen.getByText(/^Optional bridges$/i));
    await waitFor(() =>
      expect(screen.getByLabelText(/Enable Arc↔DMR gateway/i)).toBeInTheDocument(),
    );
    expect(
      await screen.findByRole("switch", { name: /Mirror Arc link commands to DMR talkgroups/i }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/Enable Arc↔EchoLink gateway/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Phase 6 · lab stopped · link mirror off · openarc\.dmr\.v0/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /Phase 6 · lab stopped · link mirror off · via asl_chan_echolink · openarc\.echolink\.v0/i,
      ),
    ).toBeInTheDocument();
  });

  it("saves lab USRP auto-bind endpoints under Optional bridges", async () => {
    const user = userEvent.setup();
    const save = vi.fn().mockResolvedValue({});
    renderArc(
      {
        arc_allstar_gateway_enabled: true,
        arc_allstar_lab_usrp_listen: "",
        arc_allstar_lab_usrp_node: "",
        arc_allstar_lab_arc_peer: "",
      },
      save,
    );

    await waitFor(() => expect(screen.getByText(/^Optional bridges$/i)).toBeInTheDocument());
    await user.click(screen.getByText(/^Optional bridges$/i));
    await waitFor(() =>
      expect(screen.getByRole("textbox", { name: /^Lab USRP node/i })).toBeInTheDocument(),
    );
    await user.type(screen.getByRole("textbox", { name: /^Lab USRP node/i }), "127.0.0.1:34001");
    await user.type(screen.getByRole("textbox", { name: /^Lab Arc peer/i }), "127.0.0.1:32101");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(save).toHaveBeenCalled());
    const patch = save.mock.calls[0][0] as Config;
    expect(patch.arc_allstar_lab_usrp_node).toBe("127.0.0.1:34001");
    expect(patch.arc_allstar_lab_arc_peer).toBe("127.0.0.1:32101");
  });
});

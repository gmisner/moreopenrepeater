import { MantineProvider } from "@mantine/core";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ConfigContext, type Config } from "../config";
import { theme } from "../theme";
import { DigirigTroubleshootWizard } from "./DigirigTroubleshootWizard";
import { vanishedRoleFor, rolesFromConfig } from "./troubleshoot";

vi.mock("../api", () => ({ api: vi.fn() }));
vi.mock("../clipboard", () => ({ copyToClipboard: vi.fn(async () => undefined) }));
vi.mock("@mantine/notifications", () => ({ notifications: { show: vi.fn() } }));

let mockRole = "operator";
vi.mock("../session", () => ({
  useSession: () => ({ session: { authenticated: true, role: mockRole, auth_required: true } }),
}));

import { api } from "../api";
import { copyToClipboard } from "../clipboard";

const CONFIG: Config = {
  radio_model: "Baofeng AR-5RM",
  radio_frequency: "147.12",
  audio_input_device: "USB Audio Device (hw:3,0)",
  audio_output_device: "USB Audio Device (hw:3,0)",
  ptt_output: "cm108",
  cos_source: "vox",
  link_radio_enabled: true,
  link_radio_model: "Yaesu FTM-7250",
  link_radio_frequency: "444.9",
  link_radio_input_device: "USB Audio Device (hw:4,0)",
  link_radio_output_device: "USB Audio Device (hw:4,0)",
  link_radio_ptt: "serial",
  link_radio_cos: "vox",
};

const VERDICT = {
  verdict: "dead_digirig_rx",
  side: "local",
  title: "No audio reaches the Digirig's input",
  action: "Check the cable from the radio's speaker (or EXT SP) jack to the Digirig.",
  reasons: ["The local radio's input is digital silence (idle -120 dBFS)."],
  idle: { local: "dead", link: "noise" },
};

function routes(path: string) {
  if (path === "/api/audio/devices") {
    return Promise.resolve([
      { name: "USB Audio Device (hw:3,0)", inputs: 1, outputs: 2, default_samplerate: 48000 },
      { name: "USB Audio Device (hw:4,0)", inputs: 1, outputs: 2, default_samplerate: 48000 },
    ]);
  }
  if (path === "/api/audio/engine") {
    return Promise.resolve({ running: true, error: null, rx_level_db: -120, cos_open: false, transmitting: false });
  }
  if (path === "/api/link-radio") {
    return Promise.resolve({ running: true, error: null, rx_level_db: -62, receiving: false, transmitting: false });
  }
  if (path === "/api/audio/troubleshoot/verdict") return Promise.resolve(VERDICT);
  return Promise.resolve({});
}

function renderWizard(config: Config = CONFIG) {
  return render(
    <MantineProvider theme={theme}>
      <ConfigContext.Provider value={{ config, loading: false, refresh: vi.fn(async () => config), save: vi.fn(), reload: vi.fn() }}>
        <DigirigTroubleshootWizard opened onClose={vi.fn()} />
      </ConfigContext.Provider>
    </MantineProvider>,
  );
}

async function openDialog() {
  return within(await screen.findByRole("dialog"));
}

describe("DigirigTroubleshootWizard", () => {
  beforeEach(() => {
    mockRole = "operator";
    vi.mocked(api).mockReset();
    vi.mocked(api).mockImplementation(((path: string) => routes(path)) as never);
    vi.mocked(copyToClipboard).mockClear();
  });

  it("shows one Stepper step per job and starts on the role map", async () => {
    renderWizard();
    const dialog = await openDialog();
    const steps = dialog.getAllByRole("button", { name: /^(Roles|USB|Idle|TX|RX|Verdict),/ });
    expect(steps.map((s) => s.textContent)).toEqual(["1Roles", "2USB", "3Idle", "4TX", "5RX", "6Verdict"]);
    expect(steps[0]).toHaveAttribute("aria-current", "step");
    expect(dialog.getByText(/Step 1 of 6/)).toBeInTheDocument();
    expect(dialog.getByText("Which radio is which")).toBeInTheDocument();
    expect(dialog.getByText("Baofeng AR-5RM")).toBeInTheDocument();
    expect(dialog.getByText("Yaesu FTM-7250")).toBeInTheDocument();
  });

  it("walks every step and copies a report that names the verdict", async () => {
    const user = userEvent.setup();
    renderWizard();
    const dialog = await openDialog();
    const titles = ["Find each Digirig", "Listen to the idle noise", "Check each transmitter", "Key up into the radio", "What to fix"];
    for (const title of titles) {
      await user.click(dialog.getByRole("button", { name: "Next" }));
      expect(await dialog.findByText(title)).toBeInTheDocument();
    }
    expect(await dialog.findByText(VERDICT.title)).toBeInTheDocument();
    expect(dialog.getByText("dead_digirig_rx")).toBeInTheDocument();

    const verdictCall = vi.mocked(api).mock.calls.find(([path]) => path === "/api/audio/troubleshoot/verdict");
    expect(verdictCall?.[1]).toMatchObject({ method: "POST", json: { side_under_test: "local", link_enabled: true } });

    await user.click(dialog.getByRole("button", { name: "Copy report" }));
    await waitFor(() => expect(copyToClipboard).toHaveBeenCalledTimes(1));
    const report = vi.mocked(copyToClipboard).mock.calls[0][0];
    expect(report).toContain("Verdict: dead_digirig_rx");
    expect(report).toContain("Yaesu FTM-7250");
    expect(report).toContain('"verdict": "dead_digirig_rx"');
  });

  it("hides the transmit and raw-sample buttons from viewers", async () => {
    mockRole = "viewer";
    const user = userEvent.setup();
    renderWizard();
    const dialog = await openDialog();
    await user.click(dialog.getByRole("button", { name: "Next" }));
    await user.click(dialog.getByRole("button", { name: "Next" }));
    expect(await dialog.findByText("Listen to the idle noise")).toBeInTheDocument();
    expect(dialog.queryByRole("button", { name: /Raw sample/ })).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Next" }));
    expect(dialog.queryByRole("button", { name: /Key TX/ })).toBeNull();
  });
});

describe("vanishedRoleFor", () => {
  const roles = rolesFromConfig(CONFIG);

  it("matches a card even after its hw number moved", () => {
    expect(vanishedRoleFor(["USB Audio Device (hw:4,0)"], roles)).toBe("link");
    expect(vanishedRoleFor(["Some Other Card (hw:9,0)"], roles)).toBe("none");
    expect(vanishedRoleFor([], roles)).toBeNull();
  });
});

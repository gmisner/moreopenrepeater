import { MantineProvider } from "@mantine/core";
import { render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../api", () => ({
  api: vi.fn(),
}));

import { api } from "../api";
import { ArcMap } from "./ArcMap";

describe("ArcMap", () => {
  beforeEach(() => {
    vi.mocked(api).mockReset();
    vi.mocked(api).mockResolvedValue({
      site_id: 3,
      link_state: "up",
      meshtastic: {
        connected: true,
        last_telemetry: { latitude: 33.45, longitude: -112.07, status_text: "Local" },
      },
      peers: [
        {
          session_ready: true,
          last_remote_telemetry: { latitude: 33.5, longitude: -112.1, status_text: "Remote site" },
        },
      ],
    });
  });

  it("shows local and peer coordinates from GET /api/arc", async () => {
    render(
      <MantineProvider>
        <ArcMap />
      </MantineProvider>,
    );
    await waitFor(() => expect(screen.getByText("33.45000")).toBeInTheDocument());
    expect(api).toHaveBeenCalledWith("/api/arc");
    expect(screen.getByText("33.50000")).toBeInTheDocument();
    expect(screen.getByText("Local")).toBeInTheDocument();
    expect(screen.getByText("Remote site")).toBeInTheDocument();
  });
});

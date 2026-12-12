import { MantineProvider } from "@mantine/core";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { Listen } from "./Listen";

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
  });

  it("shows listen-only safety copy and a path back to the dashboard", async () => {
    render(
      <MantineProvider env="test">
        <MemoryRouter>
          <Listen />
        </MemoryRouter>
      </MantineProvider>,
    );

    await waitFor(() => expect(screen.getByText("W1AW")).toBeInTheDocument());
    expect(screen.getByText(/Listen only — this page never keys the transmitter/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to dashboard/i })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });
});

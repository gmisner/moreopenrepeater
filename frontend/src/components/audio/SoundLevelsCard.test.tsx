import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MantineProvider } from "@mantine/core";
import { describe, expect, it, vi } from "vitest";
import { SoundLevelsCard } from "./SoundLevelsCard";
import type { SoundLevel } from "./types";

const driftedSpeaker: SoundLevel = {
  side: "link_output",
  card: 3,
  control: "Speaker",
  min: 0,
  max: 37,
  value: 34,
  db: -3.0,
  saved_value: 22,
  saved: false,
  kind: "volume",
};

function renderCard(overrides: Partial<Parameters<typeof SoundLevelsCard>[0]> = {}) {
  const setLevels = vi.fn();
  const setLevel = vi.fn();
  const saveUnsavedLevels = vi.fn();
  const revertLevel = vi.fn();
  render(
    <MantineProvider>
      <SoundLevelsCard
        levels={[driftedSpeaker]}
        levelNotes={[]}
        unsavedLevels
        levelsSaving={false}
        levelActionKey={null}
        isViewer={false}
        setLevels={setLevels}
        setLevel={setLevel}
        saveUnsavedLevels={saveUnsavedLevels}
        revertLevel={revertLevel}
        {...overrides}
      />
    </MantineProvider>,
  );
  return { setLevel, saveUnsavedLevels, revertLevel };
}

describe("SoundLevelsCard", () => {
  it("warns when live mixer levels differ from saved config", () => {
    renderCard();
    expect(screen.getByText(/Live .* saved/i)).toBeInTheDocument();
    expect(screen.getByText(/restart goes back/i)).toBeInTheDocument();
  });

  it("offers save and revert actions for drifted controls", async () => {
    const user = userEvent.setup();
    const { setLevel, revertLevel } = renderCard();

    await user.click(screen.getByRole("button", { name: /Save -3.0 dB/i }));
    expect(setLevel).toHaveBeenCalledWith(driftedSpeaker, 34);

    await user.click(screen.getByRole("button", { name: /Revert to -15.0 dB/i }));
    expect(revertLevel).toHaveBeenCalledWith(driftedSpeaker);
  });
});
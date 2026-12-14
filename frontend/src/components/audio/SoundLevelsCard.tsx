import { Alert, Badge, Box, Button, Card, Group, Slider, Stack, Switch, Text, Title } from "@mantine/core";
import type { Dispatch, SetStateAction } from "react";
import { SIDE_LABELS } from "./constants";
import { mixerLevelDrifted, savedSoundLevelText, soundLevelText } from "./helpers";
import type { SoundLevel } from "./types";
import { labeled } from "../FieldHint";

const SIDE_ORDER: SoundLevel["side"][] = ["input", "output", "link_input", "link_output"];

function driftMessage(level: SoundLevel) {
  if (level.saved_value == null) return "";
  const live = soundLevelText(level);
  const saved = savedSoundLevelText(level, level.saved_value);
  const restart = level.kind === "switch" ? saved : `goes back to ${saved}`;
  return `Live ${live}, saved ${saved}. A restart ${restart}.`;
}

export function SoundLevelsCard({
  levels,
  levelNotes,
  unsavedLevels,
  levelsSaving,
  levelActionKey,
  isViewer,
  setLevels,
  setLevel,
  saveUnsavedLevels,
  revertLevel,
}: {
  levels: SoundLevel[];
  levelNotes: string[];
  unsavedLevels: boolean;
  levelsSaving: boolean;
  levelActionKey: string | null;
  isViewer: boolean;
  setLevels: Dispatch<SetStateAction<SoundLevel[]>>;
  setLevel: (level: SoundLevel, value: number) => void;
  saveUnsavedLevels: () => void;
  revertLevel: (level: SoundLevel) => void;
}) {
  const groups = SIDE_ORDER.map((side) => ({
    side,
    levels: levels.filter((level) => level.side === side),
  })).filter((group) => group.levels.length > 0);

  const patchLevel = (level: SoundLevel, value: number) => {
    setLevels((prev) =>
      prev.map((item) =>
        item.side === level.side && item.control === level.control && item.card === level.card
          ? { ...item, value }
          : item,
      ),
    );
  };

  return (
    <Card withBorder padding="lg" radius="md">
      <Stack gap="md">
        <Title order={2}>{labeled("Sound card levels", <>Each radio&apos;s USB interface volume controls (repeater and linked radio when its devices are set): how loud
          receive comes in, and how loud audio goes out to the transmitter. A change takes effect right away and is
          saved here, then set again whenever that radio&apos;s audio starts. Auto Gain on a CM108 is listed under
          receive — leave it off for stable Digirig levels. A CM108 Mic playback control only loops receive audio and
          isn&apos;t listed.</>)}</Title>
        {groups.length === 0 ? (
          <Text size="sm" c="dimmed">
            {levelNotes.join(" ") || "No mixer controls found for the selected devices."}
          </Text>
        ) : (
          <Stack gap="xl">
            {groups.map((group) => (
              <Stack key={group.side} gap="sm">
                <Group gap="xs" justify="space-between" align="baseline">
                  <Title order={3} size="h4" style={{ margin: 0 }}>
                    {SIDE_LABELS[group.side]}
                  </Title>
                  <Text size="xs" c="dimmed">
                    card {group.levels[0]?.card}
                  </Text>
                </Group>
                <Stack gap="md">
                  {group.levels.map((level) => {
                    const key = `${level.side}-${level.control}-${level.card}`;
                    const busy = levelActionKey === key;
                    const drifted = mixerLevelDrifted(level);
                    if (level.kind === "switch") {
                      return (
                        <Stack key={key} gap={6}>
                          <Group justify="space-between" align="center" wrap="nowrap">
                            <Group gap="xs">
                              <Text size="sm">{level.control}</Text>
                              {drifted ? (
                                <Badge color="yellow" variant="light" size="sm">
                                  not saved
                                </Badge>
                              ) : null}
                            </Group>
                            <Switch
                              checked={level.value > 0}
                              disabled={isViewer || busy}
                              onChange={(event) => {
                                const value = event.currentTarget.checked ? 1 : 0;
                                patchLevel(level, value);
                                void setLevel(level, value);
                              }}
                              label={level.value > 0 ? "on" : "off"}
                              labelPosition="left"
                            />
                          </Group>
                          {drifted && !isViewer ? (
                            <LevelDriftAlert
                              level={level}
                              busy={busy}
                              onSave={() => void setLevel(level, level.value)}
                              onRevert={() => void revertLevel(level)}
                            />
                          ) : null}
                        </Stack>
                      );
                    }
                    return (
                      <Box key={key}>
                        <Group justify="space-between" mb={6} gap="xs" wrap="nowrap">
                          <Group gap="xs">
                            <Text size="sm" fw={500}>
                              {level.control}
                            </Text>
                            {drifted ? (
                              <Badge color="yellow" variant="light" size="sm">
                                not saved
                              </Badge>
                            ) : null}
                          </Group>
                          <Text size="sm" ff="monospace" c="dimmed">
                            {soundLevelText(level)}
                          </Text>
                        </Group>
                        <Slider
                          min={level.min}
                          max={level.max}
                          step={1}
                          value={level.value}
                          disabled={isViewer || busy}
                          size="md"
                          color="blue"
                          onChange={(value) => patchLevel(level, value)}
                          onChangeEnd={(value) => void setLevel(level, value)}
                        />
                        {drifted && !isViewer ? (
                          <Box mt="xs">
                            <LevelDriftAlert
                              level={level}
                              busy={busy}
                              onSave={() => void setLevel(level, level.value)}
                              onRevert={() => void revertLevel(level)}
                            />
                          </Box>
                        ) : null}
                      </Box>
                    );
                  })}
                </Stack>
              </Stack>
            ))}
          </Stack>
        )}
        {levelNotes.length > 0 && groups.length > 0 ? (
          <Text size="sm" c="dimmed">
            {levelNotes.join(" ")}
          </Text>
        ) : null}
        {!isViewer && unsavedLevels ? (
          <Group justify="space-between">
            <Text size="sm" c="dimmed">
              Some mixer levels differ from what&apos;s saved. A restart reapplies the saved values.
            </Text>
            <Button variant="subtle" loading={levelsSaving} onClick={() => void saveUnsavedLevels()}>
              Save all live levels
            </Button>
          </Group>
        ) : null}
      </Stack>
    </Card>
  );
}

function LevelDriftAlert({
  level,
  busy,
  onSave,
  onRevert,
}: {
  level: SoundLevel;
  busy: boolean;
  onSave: () => void;
  onRevert: () => void;
}) {
  return (
    <Alert color="yellow" variant="light" p="xs" title={driftMessage(level)}>
      <Group gap="xs" justify="flex-end">
        <Button size="compact-xs" variant="light" loading={busy} onClick={onSave}>
          Save {soundLevelText(level)}
        </Button>
        <Button size="compact-xs" variant="default" loading={busy} onClick={onRevert}>
          Revert to {savedSoundLevelText(level, level.saved_value!)}
        </Button>
      </Group>
    </Alert>
  );
}
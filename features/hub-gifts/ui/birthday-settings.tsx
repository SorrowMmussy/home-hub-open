// The giver's own birthday settings: how far ahead Home looks (longer for starred people) and which
// groups Home shows. The Birthdays list itself always shows everyone.
import { Button, Chip, ChipGroup, Dialog, DialogActions, DialogClose, DialogContent, Field, Notice, Select } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { SAVE_ERROR, giftsApi, keys, type BirthdaySettings, type Group } from './api'
import { GROUPS, GROUP_LABEL, windowOptions } from './birthdays-lib'

export function BirthdaySettingsDialog({
  settings,
  open,
  onOpenChange,
}: {
  settings: BirthdaySettings
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open ? (
        <DialogContent title="Birthday settings" size="md" description="What the Upcoming birthdays widget on Home shows.">
          <SettingsForm settings={settings} onDone={() => onOpenChange(false)} />
        </DialogContent>
      ) : null}
    </Dialog>
  )
}

export const NO_GROUPS = 'Pick at least one group.'

function SettingsForm({ settings, onDone }: { settings: BirthdaySettings; onDone: () => void }) {
  const qc = useQueryClient()
  const [windowDays, setWindowDays] = useState(settings.window_days)
  const [starDays, setStarDays] = useState(settings.star_window_days)
  const [groups, setGroups] = useState<Group[]>(settings.home_groups)
  const [groupsError, setGroupsError] = useState(false)
  const [failed, setFailed] = useState(false)
  const [busy, setBusy] = useState(false)

  function toggle(group: Group, on: boolean) {
    setGroups((old) => GROUPS.filter((g) => (g === group ? on : old.includes(g))))
    setGroupsError(false)
  }

  async function save(event: FormEvent) {
    event.preventDefault()
    setFailed(false)
    if (groups.length === 0) return setGroupsError(true)
    const body: Partial<BirthdaySettings> = {}
    if (windowDays !== settings.window_days) body.window_days = windowDays
    if (starDays !== settings.star_window_days) body.star_window_days = starDays
    if (groups.join() !== settings.home_groups.join()) body.home_groups = groups
    if (Object.keys(body).length === 0) return onDone()
    setBusy(true)
    try {
      await giftsApi.patchBirthdaySettings(body)
      await qc.invalidateQueries({ queryKey: keys.birthdays })
      onDone()
    } catch {
      setFailed(true)
      setBusy(false)
    }
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-4" noValidate>
      <Field label="Show a birthday" hint="How long before the day it appears on Home.">
        <Select options={windowOptions(windowDays)} value={String(windowDays)} onValueChange={(value) => setWindowDays(Number(value))} />
      </Field>
      <Field label="Show a starred person" hint="A longer warning for the people you never want to miss.">
        <Select options={windowOptions(starDays)} value={String(starDays)} onValueChange={(value) => setStarDays(Number(value))} />
      </Field>
      <Field label="Groups on Home" error={groupsError ? NO_GROUPS : undefined}>
        <ChipGroup>
          {GROUPS.map((group) => (
            <Chip key={group} pressed={groups.includes(group)} onPressedChange={(on) => toggle(group, on)}>
              {GROUP_LABEL[group]}
            </Chip>
          ))}
        </ChipGroup>
      </Field>
      {failed ? <Notice tone="warn">{SAVE_ERROR}</Notice> : null}
      <DialogActions className="mt-2">
        <DialogClose asChild>
          <Button variant="ghost" disabled={busy}>
            Cancel
          </Button>
        </DialogClose>
        <Button variant="primary" type="submit" loading={busy}>
          Save
        </Button>
      </DialogActions>
    </form>
  )
}

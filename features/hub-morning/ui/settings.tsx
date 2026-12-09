// Settings: the two nudges, each on or off with its time. Everything saves at once; there is no form.
// The nudge timer reads the times through the agent status route.
import { Button, ErrorState, Notice, Page, Sheet, SheetSection, SkeletonRows, Switch, TimeField, usePageTitle } from '@homehub/sdk'
import { useState } from 'react'
import { localDate, morningApi, useAction, useToday, type Settings } from './api'
import { MorningTabs } from './tabs'

type Nudge = 'nudge_morning' | 'nudge_evening'
type Save = (body: Partial<Settings>) => void

const NUDGES: { name: Nudge; label: string; description: string; start: string }[] = [
  { name: 'nudge_morning', label: 'Morning nudge', description: 'Comes only if you haven’t picked your one thing by then.', start: '08:00' },
  { name: 'nudge_evening', label: 'Evening nudge', description: 'Comes only if the day is still open. The evening stays optional.', start: '21:00' },
]

const zoneName = (zone: string) => zone.replaceAll('_', ' ')

/** This device's time zone, or null when the browser does not say. */
function deviceZone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null
  } catch {
    return null
  }
}

function NudgeRow({ nudge, saved, save }: { nudge: (typeof NUDGES)[number]; saved: string | null; save: Save }) {
  const [time, setTime] = useState(saved ?? nudge.start)
  const on = saved !== null
  return (
    <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3 py-4 first:pt-0 last:pb-0">
      <Switch
        label={nudge.label}
        description={nudge.description}
        checked={on}
        onChange={(e) => save({ [nudge.name]: e.target.checked ? time || nudge.start : null })}
        className="min-w-0 flex-1 basis-64"
      />
      {on && (
        <TimeField
          label={`${nudge.label} time`}
          labelHidden
          value={time}
          onValueChange={setTime}
          // Saved when the person leaves the field, not on every key.
          onBlur={() => {
            if (time && time !== saved) save({ [nudge.name]: time })
            else if (!time) setTime(saved ?? nudge.start)
          }}
          className="w-32"
        />
      )}
    </div>
  )
}

function SettingsBody({ settings }: { settings: Settings }) {
  const { run, error } = useAction()
  const save: Save = (body) => void run(() => morningApi.patchSettings(body))
  const device = deviceZone()
  const anyOn = settings.nudge_morning !== null || settings.nudge_evening !== null
  return (
    <div className="flex flex-col gap-4">
      <Sheet>
        <SheetSection title="Nudges" description="A reminder at a time you choose. Both are off until you switch one on.">
          <div className="flex flex-col divide-y divide-line">
            {NUDGES.map((nudge) => (
              <NudgeRow key={nudge.name} nudge={nudge} saved={settings[nudge.name]} save={save} />
            ))}
          </div>
        </SheetSection>
      </Sheet>
      {anyOn && device && device !== settings.timezone && (
        <Notice
          action={
            <Button variant="secondary" size="sm" onClick={() => save({ timezone: device })}>
              Use {zoneName(device)}
            </Button>
          }
        >
          Nudge times are in {zoneName(settings.timezone)} time.
        </Notice>
      )}
      {error && (
        <Notice tone="warn" role="alert">
          {error}
        </Notice>
      )}
    </div>
  )
}

export function SettingsPage() {
  usePageTitle('Settings', 'Morning')
  const [date] = useState(() => localDate())
  const q = useToday(date)
  return (
    <Page title="Morning" tabs={<MorningTabs />} width="narrow">
      {q.isPending ? (
        <div role="status" aria-label="Loading settings">
          <Sheet>
            <SheetSection>
              <SkeletonRows count={2} />
            </SheetSection>
          </Sheet>
        </div>
      ) : q.isError || !q.data ? (
        <ErrorState title="Couldn't load settings" onRetry={() => void q.refetch()} />
      ) : (
        <SettingsBody settings={q.data.settings} />
      )}
    </Page>
  )
}

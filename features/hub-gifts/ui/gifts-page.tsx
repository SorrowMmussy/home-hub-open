// The Gifts page: two tabs in place, Calendars (the default) and Birthdays. The tab lives in the
// address (`/gifts?tab=birthdays`), so a reload and the Home widget's link keep it.
import { Button, IconButton, Page, Tabs, TabsContent, TabsList, TabsTrigger, useIsPhone, usePageTitle } from '@homehub/sdk'
import { useCallback, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useBirthdays, type PersonOut } from './api'
import { BirthdaySettingsDialog } from './birthday-settings'
import { BirthdaysList } from './birthdays'
import { dueCount } from './birthdays-lib'
import { CalendarsList, NewCalendarDialog } from './calendars'
import { PersonDialog } from './person-dialog'

type Tab = 'calendars' | 'birthdays'

/** The open tab from `?tab=`: Calendars when it is missing or unknown. Changing it replaces the entry. */
function useTab(): [Tab, (tab: Tab) => void] {
  const [params, setParams] = useSearchParams()
  const tab: Tab = params.get('tab') === 'birthdays' ? 'birthdays' : 'calendars'
  const setTab = useCallback(
    (next: Tab) =>
      setParams(
        (current) => {
          const out = new URLSearchParams(current)
          if (next === 'calendars') out.delete('tab')
          else out.set('tab', next)
          return out
        },
        { replace: true },
      ),
    [setParams],
  )
  return [tab, setTab]
}

export function GiftsPage() {
  const [tab, setTab] = useTab()
  const phone = useIsPhone()
  const onBirthdays = tab === 'birthdays'
  usePageTitle(onBirthdays ? 'Birthdays' : null, 'Gifts')
  // Read on both tabs: the Birthdays tab shows how many gifts are to buy soon.
  const birthdays = useBirthdays()
  const [creating, setCreating] = useState(false)
  const [target, setTarget] = useState<number | 'new' | null>(null)
  const [settings, setSettings] = useState(false)

  const data = birthdays.data
  const due = data ? dueCount(data.people) : 0
  // The open person comes from the list as it is now; one that is gone closes the dialog.
  const person: PersonOut | 'new' | null = target === 'new' ? 'new' : target === null ? null : (data?.people.find((p) => p.id === target) ?? null)

  const actions = onBirthdays ? (
    <>
      {phone ? (
        <IconButton icon="settings" label="Birthday settings" disabled={!data} onClick={() => setSettings(true)} />
      ) : (
        <Button variant="secondary" icon="settings" disabled={!data} onClick={() => setSettings(true)}>
          Settings
        </Button>
      )}
      <Button variant="primary" icon="plus" disabled={!data} onClick={() => setTarget('new')}>
        Add person
      </Button>
    </>
  ) : (
    <Button variant="primary" icon="plus" onClick={() => setCreating(true)}>
      New calendar
    </Button>
  )

  return (
    <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)}>
      <Page
        title="Gifts"
        actions={actions}
        tabs={
          <TabsList aria-label="Gifts">
            <TabsTrigger value="calendars">Calendars</TabsTrigger>
            <TabsTrigger value="birthdays" {...(due > 0 ? { count: due, countLabel: `${due} to buy soon` } : null)}>
              Birthdays
            </TabsTrigger>
          </TabsList>
        }
      >
        <TabsContent value="calendars" className="mt-0">
          <CalendarsList onCreate={() => setCreating(true)} />
        </TabsContent>
        <TabsContent value="birthdays" className="mt-0">
          <BirthdaysList
            data={data}
            loading={birthdays.isLoading}
            failed={birthdays.isError}
            onRetry={() => void birthdays.refetch()}
            onAdd={() => setTarget('new')}
            onEdit={(p) => setTarget(p.id)}
          />
        </TabsContent>
      </Page>
      <NewCalendarDialog open={creating} onOpenChange={setCreating} />
      {data ? (
        <>
          <PersonDialog
            target={person}
            today={data.today}
            settings={data.settings}
            onOpenChange={(open) => {
              if (!open) setTarget(null)
            }}
          />
          <BirthdaySettingsDialog settings={data.settings} open={settings} onOpenChange={setSettings} />
        </>
      ) : null}
    </Tabs>
  )
}

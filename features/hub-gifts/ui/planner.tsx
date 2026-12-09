// One calendar: the Today section first, then the days, the shopping list, the idea bank and the
// budget as tabs. The tab lives in the address (`?tab=shopping`), so a reload keeps it.
import {
  Badge,
  Button,
  ErrorState,
  IconButton,
  Page,
  Sheet,
  SheetSection,
  Skeleton,
  SkeletonRows,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  isApiError,
  useIsPhone,
  usePageTitle,
} from '@homehub/sdk'
import { useCallback, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useCalendar, type CalendarDetail } from './api'
import { BudgetCard } from './budget'
import { DaysGrid } from './days'
import { DoorEditor } from './door-editor'
import { NotFound } from './frame'
import { IdeaBank } from './ideas'
import { SettingsDialog } from './settings'
import { ShoppingList } from './shopping'
import { TodaySection } from './today-card'

const BACK = { to: '/gifts', label: 'All calendars' }

export function PlannerPage({ id }: { id: number }) {
  const { data, isLoading, error, refetch } = useCalendar(id)
  if (isLoading) return <PlannerSkeleton />
  if (error || !data) {
    if (isApiError(error) && error.status === 404) return <NotFound />
    return <PlannerError onRetry={() => void refetch()} />
  }
  return <Planner calendar={data} />
}

function PlannerError({ onRetry }: { onRetry: () => void }) {
  usePageTitle('Gifts')
  return (
    <Page title="Calendar" back={BACK}>
      <Sheet>
        <SheetSection>
          <ErrorState title="Couldn't load this calendar" onRetry={onRetry} />
        </SheetSection>
      </Sheet>
    </Page>
  )
}

/** The planner's shape while it loads: title, the Today rows, the tab row and the days. */
function PlannerSkeleton() {
  const phone = useIsPhone()
  usePageTitle('Gifts')
  return (
    <div aria-busy="true" className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-8 w-2/3 max-w-md" />
        <Skeleton className="h-5 w-48" />
      </div>
      <Sheet>
        <div className="p-(--card-pad)">
          <SkeletonRows count={3} />
        </div>
      </Sheet>
      <Skeleton className="h-10 w-80 max-w-full" />
      <Sheet>
        <div className="grid grid-cols-2 gap-px bg-line sm:grid-cols-7">
          {Array.from({ length: phone ? 12 : 28 }, (_, i) => (
            <div key={i} className="bg-surface p-3">
              <Skeleton className="h-16" />
            </div>
          ))}
        </div>
      </Sheet>
    </div>
  )
}

type Tab = 'days' | 'shopping' | 'ideas' | 'budget'

/** The open tab from `?tab=`: Days when it is missing or unknown. Changing it replaces the entry, so Back leaves the planner. */
function useTab(): [Tab, (tab: Tab) => void] {
  const [params, setParams] = useSearchParams()
  const raw = params.get('tab')
  const tab: Tab = raw === 'shopping' || raw === 'ideas' || raw === 'budget' ? raw : 'days'
  const setTab = useCallback(
    (next: Tab) =>
      setParams(
        (current) => {
          const out = new URLSearchParams(current)
          if (next === 'days') out.delete('tab')
          else out.set('tab', next)
          return out
        },
        { replace: true },
      ),
    [setParams],
  )
  return [tab, setTab]
}

function Planner({ calendar }: { calendar: CalendarDetail }) {
  usePageTitle(calendar.title, 'Gifts')
  const phone = useIsPhone()
  const [tab, setTab] = useTab()
  const [settings, setSettings] = useState(false)
  const [openDay, setOpenDay] = useState<number | null>(null)
  const openDoor = openDay === null ? undefined : calendar.doors.find((d) => d.day === openDay)
  const toBuy = calendar.summary.to_buy_count
  const openSettings = () => setSettings(true)

  return (
    <Page
      title={calendar.title}
      back={BACK}
      badge={calendar.status === 'archived' ? <Badge tone="neutral">Archived</Badge> : undefined}
      subtitle={calendar.recipient_name ? `for ${calendar.recipient_name}. Only you see this.` : 'Only you see this.'}
      actions={
        phone ? (
          <IconButton icon="settings" label="Settings" onClick={openSettings} />
        ) : (
          <Button variant="secondary" icon="settings" onClick={openSettings}>
            Settings
          </Button>
        )
      }
    >
      <TodaySection calendar={calendar} onOpenDay={setOpenDay} />

      <Tabs value={tab} onValueChange={(value) => setTab(value as Tab)} className="mt-2">
        <TabsList aria-label="Planner">
          <TabsTrigger value="days">Days</TabsTrigger>
          <TabsTrigger value="shopping" {...(toBuy > 0 ? { count: toBuy, countLabel: `${toBuy} to buy` } : null)}>
            Shopping
          </TabsTrigger>
          <TabsTrigger value="ideas">Ideas</TabsTrigger>
          <TabsTrigger value="budget">Budget</TabsTrigger>
        </TabsList>
        <TabsContent value="days">
          <DaysGrid calendar={calendar} onOpenDay={setOpenDay} />
        </TabsContent>
        <TabsContent value="shopping">
          <ShoppingList calendar={calendar} onOpenDay={setOpenDay} />
        </TabsContent>
        <TabsContent value="ideas">
          <IdeaBank calendar={calendar} />
        </TabsContent>
        <TabsContent value="budget">
          <BudgetCard calendar={calendar} onSetBudget={openSettings} />
        </TabsContent>
      </Tabs>

      <DoorEditor
        calendar={calendar}
        door={openDoor}
        onOpenChange={(open) => {
          if (!open) setOpenDay(null)
        }}
      />
      <SettingsDialog calendar={calendar} open={settings} onOpenChange={setSettings} />
    </Page>
  )
}

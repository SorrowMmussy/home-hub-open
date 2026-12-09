// The shopping list: everything not bought yet, grouped by shop, nearest buy-by date first, then
// what is on its way. "Mark bought" (a shop) or "Mark ordered" (online) moves a gift one step.
import { EmptyState, Money, Notice, Sheet, SheetSection } from '@homehub/sdk'
import { giftsApi, useAction, type CalendarDetail, type DoorOut } from './api'
import { BuyRow } from './buy-row'
import { markLabel, onTheWay, shoppingGroups, weekdayDay } from './lib'

export function ShoppingList({ calendar, onOpenDay }: { calendar: CalendarDetail; onOpenDay: (day: number) => void }) {
  const { run, busy, error } = useAction()
  const groups = shoppingGroups(calendar.doors)
  const waiting = onTheWay(calendar.doors)
  const today = calendar.today.local_date

  const row = (door: DoorOut) => {
    const ordered = door.status === 'ordered'
    const key = `tick-${door.day}`
    return (
      <BuyRow
        key={door.day}
        line={door}
        currency={calendar.currency}
        description={`For ${weekdayDay(door.date)}${door.source === 'online' && !ordered ? ', online order' : ''}`}
        due={door.buy_by <= today}
        noBuyBy={ordered}
        mark={markLabel(door.status, door.source)}
        busy={busy === key}
        disabled={busy !== null && busy !== key}
        onMark={() => void run(key, () => giftsApi.advanceDoor(calendar.id, door.day))}
        onOpen={() => onOpenDay(door.day)}
      />
    )
  }

  return (
    <Sheet>
      {error ? (
        <SheetSection>
          <Notice tone="warn">{error}</Notice>
        </SheetSection>
      ) : null}
      {groups.length === 0 ? (
        <SheetSection>
          <EmptyState title="Nothing to buy" body="Every planned gift is bought." />
        </SheetSection>
      ) : (
        groups.map((group) => (
          <SheetSection
            key={group.shop}
            title={group.shop}
            aria-label={group.shop}
            aside={
              <span className="tabular-nums">
                {group.doors.length} {group.doors.length === 1 ? 'gift' : 'gifts'}
                {group.cents > 0 ? (
                  <>
                    , <Money cents={group.cents} currency={calendar.currency} />
                  </>
                ) : null}
              </span>
            }
          >
            <ul className="-mt-2 -mb-2 flex flex-col divide-y divide-line">{group.doors.map(row)}</ul>
          </SheetSection>
        ))
      )}
      {waiting.length > 0 ? (
        <SheetSection title="On the way" aria-label="On the way" aside="Mark arrived when it comes">
          <ul className="-mt-2 -mb-2 flex flex-col divide-y divide-line">{waiting.map(row)}</ul>
        </SheetSection>
      ) : null}
    </Sheet>
  )
}

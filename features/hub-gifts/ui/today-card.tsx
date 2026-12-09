// The Today section: what to give today, what to get ready for tomorrow, what to buy now and which
// days have no gift yet. Everything in it comes from the server's `today` block, so it and the Home
// widget always say the same thing. Today's gift is stored as given at 00:00, but it is not handed
// over yet, so this section never says "given" about it.
import { Button, Count, Icon, Notice, Row, Rows, Sheet, SheetSection, useIsPhone } from '@homehub/sdk'
import type { ReactNode } from 'react'
import { giftsApi, useAction, type CalendarDetail, type PrepLine } from './api'
import { BuyRow } from './buy-row'
import { giveLine, markLabel, prepLine, startsLine, weekdayDay } from './lib'

/** A small button beside the row on a wide screen, on its own line under the row on a phone. */
function rowAction(phone: boolean, button: ReactNode): { action?: ReactNode; below?: ReactNode } {
  return phone ? { below: <span className="mt-1 flex">{button}</span> } : { action: button }
}

function prepNote(prep: PrepLine): string | undefined {
  if (prep.action === 'plan') return undefined
  return prep.note ? `Day ${prep.day}. ${prep.note}` : `Day ${prep.day}.`
}

export function TodaySection({ calendar, onOpenDay }: { calendar: CalendarDetail; onOpenDay: (day: number) => void }) {
  const phone = useIsPhone()
  const { run, busy, error } = useAction()
  const t = calendar.today
  const s = calendar.summary
  const sourceOf = (day: number) => calendar.doors.find((d) => d.day === day)?.source ?? 'shop'
  const plan = (day: number) => (
    <Button size="sm" variant="secondary" onClick={() => onOpenDay(day)}>
      Plan day {day}
    </Button>
  )

  let first: ReactNode
  if (t.phase === 'before') {
    first = <Row title={startsLine(t, calendar.start_date)} />
  } else if (t.phase === 'running' && t.give) {
    const give = t.give
    first = give.gift_name ? (
      <Row
        leading={<Icon name="gift" size={20} />}
        title={giveLine({ ...give, note: null })}
        description={give.note ?? undefined}
      />
    ) : (
      <Row leading={<Icon name="gift" size={20} />} title={giveLine(give)} {...rowAction(phone, plan(give.day))} />
    )
  } else {
    first = <Row title="All days are done" description={`${s.given_count} of ${calendar.days} gifts given.`} />
  }

  const prep = t.prep
  const wrap = prep?.action === 'wrap' ? prep.day : null
  // A day already offered above ("Plan day 2") is not offered twice.
  const offered = new Set<number>()
  if (t.phase === 'running' && t.give && !t.give.gift_name) offered.add(t.give.day)
  if (prep?.action === 'plan') offered.add(prep.day)
  const unplanned = t.unplanned.filter((day) => !offered.has(day))
  return (
    <Sheet>
      <SheetSection title="Today" aside={weekdayDay(t.local_date)} aria-label="Today">
        <Rows>
          {first}
          {prep ? (
            <Row
              title={prepLine(prep)}
              description={prepNote(prep)}
              {...(prep.action === 'plan'
                ? rowAction(phone, plan(prep.day))
                : wrap !== null
                  ? rowAction(
                      phone,
                      <Button
                        size="sm"
                        variant="secondary"
                        loading={busy === 'wrap'}
                        disabled={busy !== null && busy !== 'wrap'}
                        onClick={() => void run('wrap', () => giftsApi.patchDoor(calendar.id, wrap, { status: 'wrapped' }))}
                      >
                        Mark wrapped
                      </Button>,
                    )
                  : null)}
            />
          ) : null}
          {t.buy_now.length > 0 ? (
            <li className="pt-3 pb-1">
              <h3 className="flex items-center gap-2 text-body font-medium text-fg">
                To buy now
                <Count value={t.buy_now.length} tone="accent" label={`${t.buy_now.length} ${t.buy_now.length === 1 ? 'gift' : 'gifts'}`} />
              </h3>
              <ul aria-label="To buy now" className="flex flex-col divide-y divide-line">
                {t.buy_now.map((line) => (
                  <BuyRow
                    key={line.day}
                    line={line}
                    currency={calendar.currency}
                    description={line.shop ?? undefined}
                    due
                    mark={markLabel(line.status, sourceOf(line.day))}
                    busy={busy === `tick-${line.day}`}
                    disabled={busy !== null && busy !== `tick-${line.day}`}
                    onMark={() => void run(`tick-${line.day}`, () => giftsApi.advanceDoor(calendar.id, line.day))}
                    onOpen={() => onOpenDay(line.day)}
                  />
                ))}
              </ul>
            </li>
          ) : null}
          {unplanned.length > 0 ? (
            <Row
              title="No gift yet"
              below={
                <span className="mt-1 flex flex-wrap gap-2">
                  {unplanned.map((day) => (
                    <Button key={day} size="sm" variant="secondary" onClick={() => onOpenDay(day)}>
                      Day {day}
                    </Button>
                  ))}
                </span>
              }
            />
          ) : null}
        </Rows>
        {error ? (
          <Notice tone="warn" className="mt-3">
            {error}
          </Notice>
        ) : null}
      </SheetSection>
    </Sheet>
  )
}

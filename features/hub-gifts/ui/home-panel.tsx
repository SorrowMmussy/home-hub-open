// The Home widget: today's gift, what to get ready tonight and how many things to buy now, per running
// calendar. Its own module so index.tsx can load it lazily; nothing else may import it statically.
// Core draws the cell and its head (title "Gifts", the gift icon, the link to /gifts).
import { Badge, Calm, Row, Rows, Widget } from '@homehub/sdk'
import { useCalendars, type CalendarOut } from './api'
import { prepLine, todaySummary } from './lib'

/** A Home widget shows three to five rows; more calendars than this get "Show all". */
const MAX_ROWS = 4

/** Calendars worth a line on Home: active and not over yet. */
export function current(calendars: CalendarOut[]): CalendarOut[] {
  return calendars.filter((c) => c.status === 'active' && c.today.phase !== 'after')
}

/** "For Mila. Wrap tonight: Snow globe." The name only when several calendars share the widget. */
function sentence(calendar: CalendarOut, named: boolean): string | undefined {
  const t = calendar.today
  const parts: string[] = []
  if (named) parts.push(calendar.recipient_name ? `For ${calendar.recipient_name}.` : `${calendar.title}.`)
  if (t.prep && t.phase === 'running') parts.push(`${prepLine(t.prep)}.`)
  return parts.length > 0 ? parts.join(' ') : undefined
}

export default function HomePanel() {
  const { data, isPending, isError, refetch } = useCalendars()
  const shown = data ? current(data) : []
  const named = shown.length > 1
  return (
    <Calm>
      <Widget
        loading={isPending}
        error={isError ? { title: "Couldn't load gifts", onRetry: () => void refetch() } : undefined}
        empty={
          !isPending && !isError && shown.length === 0
            ? { title: 'No calendar is running', action: { label: 'Plan a calendar', to: '/gifts' } }
            : undefined
        }
        action={shown.length > MAX_ROWS ? { label: 'Show all', to: '/gifts' } : undefined}
      >
        <Rows aria-label="Gift calendars">
          {shown.slice(0, MAX_ROWS).map((calendar) => {
            const buy = calendar.today.buy_now.length
            return (
              <Row
                key={calendar.id}
                href={`/gifts/${calendar.id}`}
                title={todaySummary(calendar.today, calendar.start_date)}
                description={sentence(calendar, named)}
                // On a line of its own: as a value it would squeeze the gift's name in a narrow cell.
                below={
                  buy > 0 ? (
                    <span className="mt-1 flex">
                      <Badge state="waiting">{buy} to buy now</Badge>
                    </span>
                  ) : undefined
                }
              />
            )
          })}
        </Rows>
      </Widget>
    </Calm>
  )
}

// The Home widget "Upcoming birthdays": the next few birthdays inside the giver's window, each with its
// tick and its star. Its own module so index.tsx can load it lazily; nothing else may import it statically.
// Core draws the cell and its head (the title, the icon, the link to the Birthdays tab).
import { Calm, Notice, Rows, Widget } from '@homehub/sdk'
import { useBirthdays, type PersonOut } from './api'
import { BirthdayRow, useStar, useTick } from './birthday-row'

/** A Home widget shows three to five rows; the rest is behind "Show all". */
const MAX_ROWS = 4
const LIST = '/gifts?tab=birthdays'
/** A star changes how far ahead Home looks, so a tap can take the row off Home: the toast can undo it. */
const leavesHome = (saved: PersonOut) => !saved.on_home

export default function BirthdaysPanel() {
  const { data, isPending, isError, refetch } = useBirthdays()
  const { tick, error } = useTick()
  const star = useStar(leavesHome)
  const everyone = data?.people ?? []
  const shown = everyone.filter((person) => person.on_home)
  const rows = shown.slice(0, MAX_ROWS)
  const days = data?.settings.window_days ?? 30
  return (
    <Calm>
      <Widget
        loading={isPending}
        error={isError ? { title: "Couldn't load birthdays", onRetry: () => void refetch() } : undefined}
        empty={
          !isPending && !isError && shown.length === 0
            ? {
                title: `No birthdays in the next ${days} days`,
                // With nobody on the list the way on is to add people; otherwise the list has them all.
                action: everyone.length === 0 ? { label: 'Add people', to: LIST } : { label: 'Show all', to: LIST },
              }
            : undefined
        }
        action={everyone.length > rows.length ? { label: 'Show all', to: LIST } : undefined}
      >
        {error ? <Notice tone="warn">{error}</Notice> : null}
        <Rows aria-label="Upcoming birthdays">
          {rows.map((person) => (
            <BirthdayRow
              key={person.id}
              person={person}
              compact
              onTick={(p, bought) => void tick(p, bought)}
              onStar={(p, starred) => void star(p, starred)}
            />
          ))}
        </Rows>
      </Widget>
    </Calm>
  )
}

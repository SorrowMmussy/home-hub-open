// One birthday: the tick (gift bought), the name, when it is, what the gift is and the star. The
// Birthdays tab and the Home widget draw the same row; both tick through `useTick` and star through
// `useStar`, so they always agree.
import { Badge, Checkbox, IconButton, MetaList, Row, cn, toast } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useRef, useState } from 'react'
import { SAVE_ERROR, giftsApi, keys, type BirthdaysOut, type PersonOut } from './api'
import { GROUP_LABEL, birthdayDate, relativeDay, tickLabel, turnsLabel } from './birthdays-lib'
import { StarToggle, toEdge } from './star'

/** Puts a changed person into the cached list, so the screen does not wait for the refetch. */
function usePut() {
  const qc = useQueryClient()
  return useCallback(
    (person: PersonOut) =>
      qc.setQueryData<BirthdaysOut>(keys.birthdays, (old) =>
        old ? { ...old, people: old.people.map((p) => (p.id === person.id ? person : p)) } : old,
      ),
    [qc],
  )
}

/**
 * The tick. The box turns at once and the server's answer follows; a failure puts it back and says so.
 * The year is the row's own (`birthday.year`), so a tick near New Year lands on the right birthday.
 * A tick on a birthday that has passed closes that year, and the row moves on to the next one: the toast
 * says so and can undo it.
 */
export function useTick() {
  const qc = useQueryClient()
  const put = usePut()
  const [error, setError] = useState<string | null>(null)

  const tick = useCallback(
    async (person: PersonOut, bought: boolean) => {
      const year = person.birthday.year
      setError(null)
      put({ ...person, birthday: { ...person.birthday, bought, due: person.birthday.due && !bought } })
      try {
        const saved = await giftsApi.setPersonYear(person.id, year, { bought })
        put(saved)
        if (saved.birthday.year !== year) {
          toast({
            title: `Gift for ${person.name} bought`,
            description: `The list now shows the ${saved.birthday.year} birthday.`,
            action: {
              label: 'Undo',
              onClick: () =>
                void giftsApi
                  .setPersonYear(person.id, year, { bought: !bought })
                  .then(put)
                  .then(() => qc.invalidateQueries({ queryKey: keys.birthdays }))
                  .catch(() => setError(SAVE_ERROR)),
            },
          })
        }
      } catch {
        put(person)
        setError(SAVE_ERROR)
      }
      void qc.invalidateQueries({ queryKey: keys.birthdays })
    },
    [put, qc],
  )
  return { tick, error }
}

/**
 * The star. It turns at once and the server's answer follows; a failure puts it back and says so in a
 * toast that can try again. Only the star (and whether Home shows the person) changes in the cached
 * list, so a tick made at the same moment stays. Of several quick taps on one person only the last
 * answer counts.
 * `leaves` says when the answer takes the row off the screen (Home, the Starred filter): the toast then
 * says what happened and can undo it.
 */
export function useStar(leaves?: (saved: PersonOut) => boolean) {
  const qc = useQueryClient()
  const taps = useRef(new Map<number, number>())

  const star = useCallback(
    async (person: PersonOut, starred: boolean, undo = false) => {
      const tap = (taps.current.get(person.id) ?? 0) + 1
      taps.current.set(person.id, tap)
      const last = () => taps.current.get(person.id) === tap
      const show = (change: Pick<PersonOut, 'starred'> | Pick<PersonOut, 'starred' | 'on_home'>) =>
        qc.setQueryData<BirthdaysOut>(keys.birthdays, (old) =>
          old ? { ...old, people: old.people.map((p) => (p.id === person.id ? { ...p, ...change } : p)) } : old,
        )
      // A list that is on its way was read before this tap: it must not put the old star back.
      void qc.cancelQueries({ queryKey: keys.birthdays })
      show({ starred })
      try {
        const saved = await giftsApi.patchPerson(person.id, { starred })
        if (!last()) return
        show({ starred: saved.starred, on_home: saved.on_home })
        if (!undo && leaves?.(saved)) {
          toast({
            title: `${person.name} ${starred ? 'starred' : 'unstarred'}`,
            action: { label: 'Undo', onClick: () => void star(saved, !starred, true) },
          })
        }
      } catch {
        if (!last()) return
        show({ starred: !starred })
        toast({
          title: `Couldn't ${starred ? 'star' : 'unstar'} ${person.name}`,
          description: 'Check the connection.',
          action: { label: 'Try again', onClick: () => void star(person, starred, undo) },
        })
      }
      void qc.invalidateQueries({ queryKey: keys.birthdays })
    },
    [leaves, qc],
  )
  return star
}

/**
 * "in 12 days": a waiting badge while a gift is still to buy, an accent badge today, quiet text otherwise.
 * In the list on a phone the badge drops its icon (`slim`), so the star and the pencil beside it leave
 * the facts under the name the room they had; the amber fill still marks it.
 */
function When({ person, slim }: { person: PersonOut; slim: boolean }) {
  const { days, due } = person.birthday
  const words = relativeDay(days)
  if (due) {
    return (
      <Badge state="waiting" data-due="true" className={slim ? 'max-sm:[&_svg]:hidden' : undefined}>
        {words}
      </Badge>
    )
  }
  if (days === 0) return <Badge tone="accent">{words}</Badge>
  return <span className="font-normal text-fg-2">{words}</span>
}

export type BirthdayRowProps = {
  person: PersonOut
  onTick: (person: PersonOut, bought: boolean) => void
  onStar: (person: PersonOut, starred: boolean) => void
  /** Opens the person. Left out on Home, where a row only ticks and stars. */
  onEdit?: (person: PersonOut) => void
  /** Home: the date and the age only. */
  compact?: boolean
}

export function BirthdayRow({ person, onTick, onStar, onEdit, compact }: BirthdayRowProps) {
  const b = person.birthday
  const today = b.days === 0
  const facts = compact
    ? [birthdayDate(person), turnsLabel(person)]
    : [birthdayDate(person), turnsLabel(person), GROUP_LABEL[person.group], b.gift]
  return (
    <Row
      data-person={person.id}
      data-today={today || undefined}
      // Today's row is a band from edge to edge of its sheet or its Home cell.
      className={today ? '-mx-(--card-pad) bg-accent-soft px-(--card-pad)' : undefined}
      leading={
        person.gift_on ? (
          <Checkbox checked={b.bought} onChange={(e) => onTick(person, e.target.checked)} aria-label={tickLabel(person.name)} />
        ) : (
          // No gift planned: no box, and the names still line up.
          <span aria-hidden="true" className="block size-6" />
        )
      }
      title={<span className="wrap-break-word">{person.name}</span>}
      below={<MetaList items={facts} />}
      value={<When person={person} slim={!compact} />}
      // Outside the tick's label, so a tap on the star never ticks. The two sit side by side with the last
      // icon on the row's edge: on a phone that leaves the words the room they had.
      action={
        <span className={cn('flex items-center', toEdge)}>
          <StarToggle name={person.name} on={person.starred} onChange={(starred) => onStar(person, starred)} />
          {onEdit ? <IconButton icon="pencil" label={`Edit ${person.name}`} onClick={() => onEdit(person)} /> : null}
        </span>
      }
    />
  )
}

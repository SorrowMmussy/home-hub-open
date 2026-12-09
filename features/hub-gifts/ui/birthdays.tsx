// The Birthdays tab: everyone on the list, nearest birthday first, with a tick for "gift bought".
// One sheet: the filter chips, then the rows. Adding, editing and the settings open from the page.
import { Button, Chip, ChipGroup, EmptyState, ErrorState, Notice, Rows, Sheet, SheetSection, SkeletonRows, Toolbar } from '@homehub/sdk'
import { useCallback, useState } from 'react'
import type { BirthdaysOut, PersonOut } from './api'
import { BirthdayRow, useStar, useTick } from './birthday-row'
import { FILTERS, emptyFilterTitle, filterPeople, type Filter } from './birthdays-lib'

export type BirthdaysListProps = {
  data: BirthdaysOut | undefined
  loading: boolean
  failed: boolean
  onRetry: () => void
  onAdd: () => void
  onEdit: (person: PersonOut) => void
}

export function BirthdaysList({ data, loading, failed, onRetry, onAdd, onEdit }: BirthdaysListProps) {
  const [filter, setFilter] = useState<Filter>('all')
  const { tick, error } = useTick()
  // Under the Starred filter a star taken off takes the row away: the toast can bring it back.
  const star = useStar(useCallback((saved: PersonOut) => filter === 'starred' && !saved.starred, [filter]))

  if (loading) {
    return (
      <Sheet>
        <div aria-busy="true" className="px-(--card-pad) py-2">
          <SkeletonRows count={4} />
        </div>
      </Sheet>
    )
  }
  if (failed || !data) {
    return (
      <Sheet>
        <SheetSection>
          <ErrorState title="Couldn't load the birthdays" onRetry={onRetry} />
        </SheetSection>
      </Sheet>
    )
  }
  if (data.people.length === 0) {
    return (
      <Sheet>
        <SheetSection>
          <EmptyState
            title="No birthdays yet"
            body="Add the people you buy a birthday gift for. Tick a gift when it is bought."
            action={
              <Button variant="secondary" onClick={onAdd}>
                Add person
              </Button>
            }
          />
        </SheetSection>
      </Sheet>
    )
  }

  const shown = filterPeople(data.people, filter)
  return (
    <Sheet>
      <Toolbar>
        <ChipGroup type="single" label="Show" value={filter} onValueChange={(value) => setFilter((value as Filter | null) ?? 'all')}>
          {FILTERS.map((option) => (
            <Chip key={option.value} value={option.value} icon={option.icon}>
              {option.label}
            </Chip>
          ))}
        </ChipGroup>
      </Toolbar>
      {error ? (
        <SheetSection>
          <Notice tone="warn">{error}</Notice>
        </SheetSection>
      ) : null}
      <SheetSection>
        {shown.length === 0 ? (
          <EmptyState title={emptyFilterTitle(filter)} />
        ) : (
          <Rows aria-label="Birthdays" className="-my-2">
            {shown.map((person) => (
              <BirthdayRow
                key={person.id}
                person={person}
                onTick={(p, bought) => void tick(p, bought)}
                onStar={(p, starred) => void star(p, starred)}
                onEdit={onEdit}
              />
            ))}
          </Rows>
        )}
      </SheetSection>
    </Sheet>
  )
}

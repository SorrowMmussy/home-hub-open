// History: a done-list. How many days the person showed up (a number that only grows, never a streak)
// and the latest days with their one thing. A day without one is simply not listed; nothing is red.
import { Badge, Button, Cell, EmptyState, ErrorState, MetaList, Page, Row, Rows, Sheet, SheetGrid, SheetSection, SkeletonRows, SkeletonStat, Stat, formatDate, formatNumber, usePageTitle } from '@homehub/sdk'
import { useHistory, useLocalDate, type History, type HistoryDay } from './api'
import { extrasText, outcomeWord } from './lib'
import { MorningTabs } from './tabs'

function DayRow({ day }: { day: HistoryDay }) {
  const word = outcomeWord(day)
  return (
    <Row
      title={day.title}
      description={<MetaList items={[formatDate(day.date, 'weekday'), extrasText(day)]} />}
      value={word === 'Done' ? <Badge state="ok">Done</Badge> : word === 'Partly' ? <Badge>Partly</Badge> : undefined}
      below={day.win ? <span className="text-meta text-fg-2">Win: {day.win}</span> : undefined}
    />
  )
}

function HistoryBody({ h }: { h: History }) {
  if (h.days.length === 0 && h.showed_up.total === 0) {
    return (
      <Sheet>
        <SheetSection>
          <EmptyState
            title="Nothing here yet"
            body="Each day you pick one thing shows up here, with a mark once it is done."
            action={
              <Button variant="secondary" to="/morning">
                Pick today’s one thing
              </Button>
            }
          />
        </SheetSection>
      </Sheet>
    )
  }
  return (
    <Sheet>
      <SheetGrid columns={2} phoneColumns={2}>
        <Cell>
          <Stat
            label={`Days you showed up in ${formatDate(h.date, 'month-name')}`}
            value={formatNumber(h.showed_up.month)}
            note={`${formatNumber(h.showed_up.total)} in all`}
            size="md"
          />
        </Cell>
        <Cell>
          <Stat label="One things done" value={formatNumber(h.highlights_done)} note="Since you started" size="md" />
        </Cell>
      </SheetGrid>
      <SheetSection title="Your one things" aside={h.days.length > 0 ? 'Newest first' : undefined}>
        {h.days.length > 0 ? (
          <Rows aria-label="Your one things">
            {h.days.map((day) => (
              <DayRow key={day.date} day={day} />
            ))}
          </Rows>
        ) : (
          <EmptyState title="No one thing in the last three months" body="Older days are still counted above." />
        )}
      </SheetSection>
    </Sheet>
  )
}

export function HistoryPage() {
  usePageTitle('History', 'Morning')
  const date = useLocalDate()
  const query = useHistory(date)
  return (
    <Page title="Morning" tabs={<MorningTabs />} width="narrow">
      {query.isPending ? (
        <div role="status" aria-label="Loading history">
          <Sheet>
            <SheetGrid columns={2} phoneColumns={2}>
              <Cell>
                <SkeletonStat />
              </Cell>
              <Cell>
                <SkeletonStat />
              </Cell>
            </SheetGrid>
            <SheetSection>
              <SkeletonRows count={5} />
            </SheetSection>
          </Sheet>
        </div>
      ) : query.isError || !query.data ? (
        <ErrorState title="Couldn't load your history" onRetry={() => void query.refetch()} />
      ) : (
        <HistoryBody h={query.data} />
      )}
    </Page>
  )
}

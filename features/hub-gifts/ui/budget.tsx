// Budget: what is spent, what is still planned and the budget of one calendar. Three stats that never
// count the same money twice, and one meter of the whole plan with the budget as its tick.
import {
  Badge,
  Button,
  Cell,
  Meter,
  Money,
  Notice,
  Sheet,
  SheetGrid,
  SheetSection,
  Stat,
  usePrivateText,
} from '@homehub/sdk'
import type { CalendarDetail } from './api'
import { budgetOf, roundMoney } from './lib'

export function BudgetCard({ calendar, onSetBudget }: { calendar: CalendarDetail; onSetBudget: () => void }) {
  const hide = usePrivateText()
  const s = calendar.summary
  const currency = calendar.currency
  const b = budgetOf(s.spent_cents, s.planned_cents, calendar.budget_cents)
  const money = (cents: number) => roundMoney(cents, currency)
  const amount = (cents: number) => <Money cents={cents} currency={currency} whole={cents % 100 === 0} />
  const unpriced = calendar.doors.filter((d) => d.gift_name && d.price_cents === null).length
  const unpricedLine = unpriced > 0 ? `${unpriced} ${unpriced === 1 ? 'gift has' : 'gifts have'} no price yet.` : null
  const over = b.left !== null && b.left < 0
  const sentence = [b.left !== null && b.left >= 0 ? hide(`${money(b.left)} left after everything planned.`) : null, unpricedLine]
    .filter(Boolean)
    .join(' ')

  return (
    <section aria-label="Budget">
      <Sheet>
        <SheetGrid columns={3}>
          <Cell>
            <Stat label="Spent" value={amount(b.spent)} />
          </Cell>
          <Cell>
            <Stat label="Still planned" value={amount(b.stillPlanned)} />
          </Cell>
          <Cell>
            <Stat
              label="Budget"
              value={b.budget === null ? <span className="text-fg-3">Not set</span> : amount(b.budget)}
              note={
                b.budget === null ? (
                  <Button size="sm" variant="ghost" onClick={onSetBudget} className="-ml-2.5">
                    Set a budget
                  </Button>
                ) : undefined
              }
            />
          </Cell>
        </SheetGrid>
        {b.budget !== null ? (
          <SheetSection>
            <div className="flex flex-col gap-4">
              <Meter
                private
                label="Planned spending"
                value={b.planned}
                max={Math.max(b.budget, b.planned)}
                target={b.budget}
                valueText={hide(`${money(b.planned)} of ${money(b.budget)}`)}
                tone={over ? 'warn' : 'accent'}
                aside={over ? <Badge state="warning">Over the budget</Badge> : undefined}
                note={sentence || undefined}
              />
              {over && b.left !== null ? (
                <Notice
                  tone="warn"
                  action={
                    <Button size="sm" variant="secondary" onClick={onSetBudget}>
                      Change budget
                    </Button>
                  }
                >
                  {hide(`The plan is ${money(-b.left)} over the budget.`)}
                </Notice>
              ) : null}
            </div>
          </SheetSection>
        ) : unpricedLine ? (
          <SheetSection>
            <p className="text-meta text-fg-2">{unpricedLine}</p>
          </SheetSection>
        ) : null}
      </Sheet>
    </section>
  )
}

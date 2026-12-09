// The Home widget: the one thing with its round tick, the extras as small ticks, and one action. Its
// own module so index.tsx can load it lazily; nothing else in the app may import it statically, or it
// moves back into the main bundle.
import { Calm, Widget } from '@homehub/sdk'
import { useAction, useLocalDate, useToday } from './api'
import { TwoMinuteStart } from './blocks'
import { dayParts, dayPhase, doneText, isEvening } from './lib'
import { ClosedLine, Extras, Highlight } from './today'

/** Home panel. Core draws the cell, its head (icon, title, link); the kit's Widget draws the states. */
export default function TodayPanel() {
  const date = useLocalDate()
  const query = useToday(date)
  const { run } = useAction()
  const t = query.data
  const phase = t ? dayPhase(t) : 'pick'
  const { one, extras } = t ? dayParts(t) : { one: undefined, extras: [] }
  const evening = !!t && phase === 'day' && isEvening(t.settings, new Date())
  return (
    <Calm>
      <Widget
        loading={query.isPending}
        error={query.isError ? { title: "Couldn't load today", onRetry: () => void query.refetch() } : undefined}
        aside={t && phase === 'day' ? doneText(t.mits) : undefined}
        empty={t && phase === 'pick' ? { title: 'What’s today’s one thing?', action: { label: 'Pick it', to: '/morning/plan' } } : undefined}
        action={evening ? { label: 'Close the day', to: '/morning/evening' } : undefined}
      >
        {t && (
          <div className="flex flex-col gap-3">
            {one && <Highlight mit={one} when={t.day?.when} run={run} compact />}
            {one && !one.done && phase === 'day' && !evening && <TwoMinuteStart mitId={one.id} compact />}
            <Extras mits={extras} run={run} compact />
            {phase === 'closed' && (
              <div className={one || extras.length > 0 ? 'border-t border-line pt-3' : undefined}>
                <ClosedLine />
              </div>
            )}
          </div>
        )}
      </Widget>
    </Calm>
  )
}

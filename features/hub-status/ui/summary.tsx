// The Home widget. Loaded lazily, so its code is fetched only when the widget is on Home.
// It imports only the kit and ./shared, never ./index (that would pull the page into this chunk).
import { Row, Rows, TextLink, Widget } from '@homehub/sdk'
import {
  StateBadge,
  StateIcon,
  ago,
  byWorst,
  counts,
  notOperational,
  useNow,
  useStatus,
  type State,
} from './shared'

/** How many problems the widget lists; the page has the rest. */
const ROWS = 3

/** The state line's icon: green when all work, red when something is down, amber for the rest. */
function lineState(overall: State): State {
  return overall === 'operational' || overall === 'outage' ? overall : 'degraded'
}

export default function StatusSummaryPanel() {
  const { data, error, isPending, refetch } = useStatus()
  const now = useNow()
  const reported = data?.reported_at ?? null
  const problems = data && reported ? byWorst(notOperational(data.components)) : []

  return (
    <Widget
      aside={
        reported ? (
          <>
            Checked <time dateTime={reported}>{ago(reported, now)}</time>
          </>
        ) : undefined
      }
      loading={isPending}
      error={error && !data ? { title: "Couldn't load the status", onRetry: () => void refetch() } : undefined}
    >
      {data && reported ? (
        <>
          <p
            role="status"
            aria-live="polite"
            data-testid="status-counts"
            className="flex items-center gap-2.5 text-body font-medium text-fg"
          >
            <StateIcon state={lineState(data.overall)} />
            {counts(data.components)}
          </p>
          {problems.length > 0 ? (
            <Rows aria-label="Needs attention">
              {problems.slice(0, ROWS).map((c) => (
                <Row key={c.id} title={c.name} description={c.summary || undefined} value={<StateBadge state={c.state} />} />
              ))}
            </Rows>
          ) : null}
          {problems.length > ROWS ? (
            <div>
              <TextLink to="/status" standalone>
                Show all {problems.length}
              </TextLink>
            </div>
          ) : null}
        </>
      ) : data ? (
        <div className="flex flex-col gap-1">
          <p role="status" aria-live="polite" className="flex items-center gap-2.5 text-body font-medium text-fg">
            <StateIcon state="unknown" />
            No report yet
          </p>
          {data.message ? <p className="text-meta text-fg-2">{data.message}</p> : null}
        </div>
      ) : null}
    </Widget>
  )
}

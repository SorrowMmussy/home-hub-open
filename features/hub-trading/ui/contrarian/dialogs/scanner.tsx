// The Scanner dialog: read-only. The scanner's state, what needs a look, the setup
// hints, the last run of each job, each company source's last fetch, today's requests per source,
// the queue and the last 20 alerts with their state. The same data as `GET /health`.
import {
  Badge,
  DataTable,
  Dialog,
  DialogContent,
  ErrorState,
  MetaList,
  Notice,
  Row,
  Rows,
  SectionHeader,
  SkeletonRows,
  formatDuration,
  usePrivateText,
  type ApiError,
} from '@homehub/sdk'
import type { UseQueryResult } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { count, parseMoment, when } from '../format'
import type { Health, RunOut } from '../types'
import { alertStatus, plain, priceNote, runCounts, scannedWords, scannerLook, sourceName } from '../words'

const JOBS: { key: string; words: string }[] = [
  { key: 'events', words: 'Events: news and filings' },
  { key: 'daily', words: 'Daily scan' },
  { key: 'weekly', words: 'Weekly refresh' },
]

type JobRow = { key: string; words: string; run: RunOut | undefined; state: string }

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <SectionHeader title={title} level={3} />
      {children}
    </section>
  )
}

function took(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return 'Not known'
  return formatDuration(Math.max(1, Math.round(seconds)), { unit: 's' })
}

function Body({ h }: { h: Health }) {
  const hide = usePrivateText()
  const look = scannerLook(h.state)
  const companies = typeof h.universe.companies === 'number' ? h.universe.companies : null
  const jobs: JobRow[] = JOBS.map((job) => ({ ...job, run: h.runs[job.key], state: h.checks.find((c) => c.name === job.key)?.state ?? (h.runs[job.key] ? 'ok' : 'idle') }))
  const issues = h.checks.filter((c) => c.state === 'late' || c.state === 'failing')
  const sources = Object.entries(h.sources)
  const requests = Object.entries(h.requests_today).map(([host, r]) => ({ host, ...r }))
  const prices = priceNote(h.prices.note)
  const filings = h.queue.filings ?? 0
  const priceQueue = h.queue.prices ?? 0
  return (
    <div className="flex flex-col gap-6">
      <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-body text-fg-2">
        <span>{scannedWords(companies, h.runs.daily?.started_at)}</span>
        <Badge state={look.state}>{look.label}</Badge>
      </p>

      {issues.length > 0 || !h.sec_contact || prices ? (
        <div className="flex flex-col gap-2">
          {issues.map((c) => (
            <Notice key={c.name} tone={c.state === 'failing' ? 'out' : 'warn'}>
              {plain(c.words)}
            </Notice>
          ))}
          {!h.sec_contact ? <Notice tone="info">Company filings are not downloaded: the SEC asks for a contact address first. Set it on the server.</Notice> : null}
          {prices ? <Notice tone="info">{prices}</Notice> : null}
        </div>
      ) : null}

      <Part title="Jobs">
        <DataTable
          caption="Jobs"
          rowKey="key"
          rows={jobs}
          phone={(job) => (
            <Row
              title={job.words}
              description={job.run ? <MetaList items={[when(job.run.started_at), took(job.run.duration_s)]} /> : 'Not run yet'}
              below={job.run ? <JobResult job={job} /> : undefined}
            />
          )}
          columns={[
            { key: 'job', header: 'Job', cell: (job) => job.words },
            { key: 'last', header: 'Last run', cell: (job) => (job.run ? <span className="whitespace-nowrap">{when(job.run.started_at)}</span> : 'Not run yet') },
            { key: 'took', header: 'Took', numeric: true, cell: (job) => (job.run ? took(job.run.duration_s) : 'Not known') },
            { key: 'result', header: 'Result', cell: (job) => <JobResult job={job} /> },
          ]}
        />
      </Part>

      <Part title="Company sources">
        {sources.length === 0 ? (
          <p className="text-body text-fg-2">Not run yet</p>
        ) : (
          <Rows>
            {sources.map(([name, s]) => (
              <Row
                key={name}
                title={name}
                description={s.error ? <span className="text-out-ink">{plain(String(s.error))}</span> : s.last_fetch ? `Last fetch ${when(String(s.last_fetch))}` : 'Not fetched yet'}
              />
            ))}
          </Rows>
        )}
      </Part>

      <Part title="Requests today">
        <DataTable
          caption="Requests today"
          rowKey="host"
          rows={requests}
          columns={[
            { key: 'source', header: 'Source', cell: (r) => sourceName(r.host) },
            { key: 'used', header: 'Used', numeric: true, cell: (r) => count(r.used) },
            { key: 'limit', header: 'Daily limit', numeric: true, cell: (r) => count(r.budget) },
          ]}
        />
        <p className="text-meta text-fg-2">
          Waiting: {count(filings)} {filings === 1 ? 'filing' : 'filings'} and {count(priceQueue)} {priceQueue === 1 ? 'price' : 'prices'}.
        </p>
      </Part>

      <Part title="Last alerts">
        {h.alerts.length === 0 ? (
          <p className="text-body text-fg-2">No alerts yet</p>
        ) : (
          <Rows>
            {h.alerts.slice(0, 20).map((a) => {
              const at = parseMoment(a.created_at)
              return (
                <Row
                  key={a.id}
                  title={hide(plain(a.text))}
                  description={<MetaList items={[at ? `${when(at)}` : 'Not known', alertStatus(a.status, a.attempts)]} />}
                />
              )
            })}
          </Rows>
        )}
      </Part>
    </div>
  )
}

function JobResult({ job }: { job: JobRow }) {
  if (!job.run) return <Badge state="scheduled">Not run yet</Badge>
  const look = scannerLook(job.state)
  const sentence = job.run.error ? plain(job.run.error) : runCounts(job.run.counts)
  return (
    <span className="inline-flex flex-wrap items-center gap-x-2 gap-y-1">
      <Badge state={look.state}>{look.label}</Badge>
      {sentence ? <span className="text-meta text-fg-2">{sentence}</span> : null}
    </span>
  )
}

export function ScannerDialog({ open, onOpenChange, health }: { open: boolean; onOpenChange: (open: boolean) => void; health: UseQueryResult<Health, ApiError> }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent title="Scanner" description="What the scanner did and when." size="lg" phone="sheet" data-testid="scanner-dialog">
        {health.isError ? (
          <ErrorState title="Couldn't load the scanner" onRetry={() => void health.refetch()} />
        ) : !health.data ? (
          <SkeletonRows count={6} data-first-load="" />
        ) : (
          <Body h={health.data} />
        )}
      </DialogContent>
    </Dialog>
  )
}

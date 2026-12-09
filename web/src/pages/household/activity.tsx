import { Button, DataTable, MetaList, Notice, Row, SheetSection, cn, focusRing, type DataTableColumn } from '@homehub/sdk'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { actionLabel, roleLabel } from '../../family/actions'
import { auditKey, calls, type AuditLine } from '../../family/api'
import { When, moduleName } from './common'

const AUDIT_PAGE = 50

/** The words of a line's detail: module names and roles in plain words, anything else as it is. */
function detailText(line: AuditLine, names: Record<string, string>): string | null {
  if (line.action === 'modules_changed') {
    const list = (line.detail ?? '').split(',').filter(Boolean)
    return list.length ? `Can open ${list.map((n) => moduleName(n, names)).join(', ')}` : 'Can open no modules'
  }
  if (!line.detail) return null
  if (line.action === 'member_role') return roleLabel(line.detail)
  return line.detail
}

/** Who and where a line is about, and its detail: the quiet line under what happened. */
function facts(line: AuditLine, names: Record<string, string>) {
  return [line.subject, line.space ? `in ${line.space}` : null, detailText(line, names)]
}

const by = (line: AuditLine) => line.actor ?? 'System'

/** Shown once the last page is in: Load more has gone, so focus lands here instead of on the page's top. */
const focusOnMount = (el: HTMLElement | null) => el?.focus()

/** Activity: who changed what in the household, newest first, 50 lines at a time. */
export function ActivitySection({ names }: { names: Record<string, string> }) {
  const log = useInfiniteQuery({
    queryKey: auditKey,
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) => calls.audit(AUDIT_PAGE, pageParam),
    getNextPageParam: (last) => (last.length < AUDIT_PAGE ? undefined : last[last.length - 1]?.id),
  })
  const lines = log.data?.pages.flat() ?? []
  // What Load more brought, said without moving focus (WCAG 4.1.3); `ended` once nothing older is left.
  const [loaded, setLoaded] = useState('')
  const [ended, setEnded] = useState(false)

  async function loadMore() {
    const before = lines.length
    const result = await log.fetchNextPage()
    if (result.isFetchNextPageError) return
    const added = (result.data?.pages.flat().length ?? before) - before
    setLoaded(added === 1 ? '1 more line loaded.' : `${added} more lines loaded.`)
    if (!result.hasNextPage) setEnded(true)
  }

  const columns: DataTableColumn<AuditLine>[] = [
    { key: 'when', header: 'When', cell: (line) => <When at={line.at} className="whitespace-nowrap text-fg-2" /> },
    {
      key: 'what',
      header: 'What',
      cell: (line) => (
        <>
          <p>{actionLabel(line.action)}</p>
          <MetaList items={facts(line, names)} />
        </>
      ),
    },
    { key: 'by', header: 'By', cell: by },
  ]

  return (
    <SheetSection title="Activity" description="Who changed what in the household, newest first.">
      <DataTable
        data-testid="household-log"
        caption="Household activity"
        columns={columns}
        rows={lines}
        rowKey="id"
        loading={log.isPending}
        error={log.isError && !log.data ? { title: "Couldn't load the activity", onRetry: () => void log.refetch() } : undefined}
        empty={{ title: 'Nothing here yet', body: 'Invites, people joining and changes to access show here.' }}
        phone={(line) => (
          <Row
            title={actionLabel(line.action)}
            description={<MetaList items={facts(line, names)} />}
            below={<MetaList items={[<When key="when" at={line.at} />, `By ${by(line)}`]} />}
          />
        )}
      />
      {log.isFetchNextPageError ? (
        <Notice tone="out" className="mt-3">
          Couldn't load more of the activity. Try again.
        </Notice>
      ) : null}
      <p role="status" className="sr-only">
        {loaded}
      </p>
      {log.hasNextPage ? (
        <div className="mt-4">
          <Button variant="secondary" loading={log.isFetchingNextPage} onClick={() => void loadMore()}>
            Load more
          </Button>
        </div>
      ) : ended ? (
        <p ref={focusOnMount} tabIndex={-1} className={cn('mt-4 rounded-sm text-meta text-fg-3', focusRing)}>
          That is all of the activity.
        </p>
      ) : null}
    </SheetSection>
  )
}

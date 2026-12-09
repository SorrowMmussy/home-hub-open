import { DataTable, Row, SheetSection, formatDate, type DataTableColumn } from '@homehub/sdk'
import { actionLabel } from '../../family/actions'
import { useSecurityLog, type SecurityLine } from '../../family/api'

// The server writes its times in UTC without an offset (SQLite keeps no zone), and a string with a time
// and no offset could mean two moments, so this page reads them as UTC and hands the kit a Date.
function parseUtc(value: string): Date {
  return new Date(/(Z|[+-]\d\d:?\d\d)$/.test(value) ? value : `${value}Z`)
}

type Line = SecurityLine & { key: number; when: Date }

/** The moment in the Hub's form, in a `time` element; a time that cannot be read shows as it came. */
function When({ line }: { line: Line }) {
  const text = formatDate(line.when, 'time')
  return (
    <time dateTime={text ? line.when.toISOString() : undefined} className="whitespace-nowrap">
      {text || line.at}
    </time>
  )
}

/** The action in plain words; a code with no words shows as it is. The detail goes on a quiet second line. */
function What({ line }: { line: Line }) {
  return (
    <>
      <span className="block">{actionLabel(line.action)}</span>
      {line.detail ? <span className="block text-meta text-fg-3">{line.detail}</span> : null}
    </>
  )
}

const columns: DataTableColumn<Line>[] = [
  { key: 'when', header: 'When', cell: (line) => <When line={line} /> },
  { key: 'what', header: 'What', cell: (line) => <What line={line} /> },
  { key: 'by', header: 'By', cell: (line) => <span className="text-fg-2">{line.actor}</span> },
]

/** "Security log": sign-ins and changes to the account, newest first, as the server sends them. */
export function SecurityLogSection() {
  const log = useSecurityLog()
  const rows: Line[] = (log.data ?? []).map((line, i) => ({ ...line, key: i, when: parseUtc(line.at) }))
  return (
    <SheetSection title="Security log" aside="Sign-ins and changes to your account, newest first">
      <DataTable
        data-testid="security-log"
        caption="Security log"
        columns={columns}
        rows={rows}
        rowKey="key"
        loading={log.isPending}
        empty={{ title: 'Nothing in the log yet', body: 'Your next sign-in will show here.' }}
        error={log.isError ? { title: "Couldn't load the security log", body: 'Check the connection and try again.', onRetry: () => void log.refetch() } : undefined}
        phone={(line) => (
          <Row
            title={actionLabel(line.action)}
            description={
              <>
                <When line={line} /> by {line.actor}
              </>
            }
            below={line.detail ?? undefined}
          />
        )}
      />
    </SheetSection>
  )
}

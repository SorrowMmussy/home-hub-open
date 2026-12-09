import * as React from 'react'
import { focusRing, focusRingInset } from './actions'
import { cn } from './cn'
import { Rows, TD, TH } from './data'
import { EmptyState, ErrorState, Skeleton, SkeletonRows } from './feedback'
import { useIsPhone } from './hooks'
import { Icon } from './icons'

/*
 * DataTable: records in columns. A real table with a caption and column headers, hairline
 * rows, numbers right-aligned and tabular. On a phone it becomes `Rows` (`phone`) or scrolls sideways
 * inside its own box (5.4), never the page.
 */

type Hooks = { id?: string; [key: `data-${string}`]: string | undefined } & React.AriaAttributes

/** Attributes for one row's `tr`: the `data-*` hooks that module tests read. */
export type DataTableRowHooks = { id?: string; [key: `data-${string}`]: string | number | undefined } & React.AriaAttributes

/** The fields of a row that can tell rows apart (their values are strings or numbers). */
type KeyField<T> = { [K in keyof T]: T[K] extends string | number ? K : never }[keyof T]

export type DataTableColumn<T> = {
  /** Tells the columns apart: the React key, and the name a sort refers to. */
  key: string
  /** The header, in sentence case. */
  header: React.ReactNode
  /** Keeps the header for screen readers and draws none (a column of row actions). */
  headerHidden?: boolean
  /** What the cell holds for one row. A private value is a `Money` or a `Private`. */
  cell: (row: T) => React.ReactNode
  /** Numbers: right-aligned and tabular, the header aligned the same way. */
  numeric?: boolean
  /** Shows the column only from this width. What it holds must also be in what the row opens. */
  from?: 'md' | 'lg' | 'xl'
  /** Makes the header a sort button. Compares two rows for the ascending order. */
  sort?: (a: T, b: T) => number
}

export type DataTableSort = { column: string; direction: 'ascending' | 'descending' }

export type DataTableProps<T> = {
  /** Names the table for screen readers ("Payments"). The heading above the table shows the words on screen. */
  caption: string
  columns: DataTableColumn<T>[]
  rows: readonly T[]
  /** The field that tells rows apart (`"id"`), or a function that gives the key. */
  rowKey: KeyField<T> | ((row: T) => React.Key)
  /** On a phone each row is drawn as this `Row`, in `Rows`. Without it the table scrolls sideways in its box. */
  phone?: (row: T) => React.ReactNode
  /** Attributes for each row's `tr` (`data-testid`, `data-id`). */
  rowProps?: (row: T) => DataTableRowHooks
  /**
   * The row opens something. The first cell holds a button named by the row and the whole row is its hit
   * area, so the first column has no `from` and the row holds text only. A press anywhere on the row
   * moves focus to that button before `onRowClick` runs, so a dialog that gives focus back to what had
   * it lands on the row when it closes.
   */
  onRowClick?: (row: T) => void
  /** The name of a clickable row's button, when the first cell's text does not say enough. */
  rowLabel?: (row: T) => string
  /** `compact` draws 36px rows for dense reference lists; on touch rows stay 48. */
  density?: 'default' | 'compact'
  /** Splits the rows into groups, in the order each group first appears, under a heading row each. */
  groupBy?: (row: T) => string
  /** The words of a group's heading, on its left. The group's key by default. */
  groupLabel?: (group: string, rows: T[]) => React.ReactNode
  /** Quiet words on the right of a group's heading, in line with the last column ("net −€100"). */
  groupAside?: (group: string, rows: T[]) => React.ReactNode
  /** The sort, from code (a URL parameter). Leave it out and the table keeps its own. */
  sort?: DataTableSort | null
  /** The first sort of a table that keeps its own. */
  defaultSort?: DataTableSort
  onSortChange?: (sort: DataTableSort) => void
  /** With no rows yet: skeleton rows in the table's shape. With rows: they stay, at 60%, until the new ones come. */
  loading?: boolean
  /** Shown instead of the table when there are no rows: what will show here and the one way to make it show. */
  empty?: { title: React.ReactNode; body?: React.ReactNode; action?: React.ReactNode }
  /** Shown instead of the table when the rows could not load, with "Try again". */
  error?: { title: React.ReactNode; body?: React.ReactNode; onRetry?: () => void }
} & Hooks

// Inside a padded part (a SheetSection, a Cell, a dialog) the table reaches out to its edges, so the
// hairlines run edge to edge while the text lines up with the heading above. Straight in a Sheet it has
// no padding to reach into, and the rows or states drawn instead of it take the padding themselves.
const place = '[--table-out:var(--card-pad)] [--table-in:0px] [[data-sheet]>&]:[--table-out:0px] [[data-sheet]>&]:[--table-in:var(--card-pad)]'

const fromClass = { md: 'hidden md:table-cell', lg: 'hidden lg:table-cell', xl: 'hidden xl:table-cell' }
const fromRank = { md: 1, lg: 2, xl: 3 }

// The first and last shown cells take the edge padding. A column with `from` changes which ones those
// are at each width, so each cell names its padding per breakpoint.
const leftEdge = [
  { edge: 'pl-(--card-pad)', inner: '' },
  { edge: 'md:pl-(--card-pad)', inner: 'md:pl-3' },
  { edge: 'lg:pl-(--card-pad)', inner: 'lg:pl-3' },
  { edge: 'xl:pl-(--card-pad)', inner: 'xl:pl-3' },
]
const rightEdge = [
  { edge: 'pr-(--card-pad)', inner: '' },
  { edge: 'md:pr-(--card-pad)', inner: 'md:pr-3' },
  { edge: 'lg:pr-(--card-pad)', inner: 'lg:pr-3' },
  { edge: 'xl:pr-(--card-pad)', inner: 'xl:pr-3' },
]

function edgeClasses(columns: { from?: 'md' | 'lg' | 'xl' }[]): string[] {
  const shownAt = (level: number) => columns.map((column) => column.from === undefined || fromRank[column.from] <= level)
  const levels = [0, 1, 2, 3].map(shownAt)
  return columns.map((_, i) => {
    const classes: string[] = []
    let wasFirst = false
    let wasLast = false
    levels.forEach((shown, level) => {
      const first = shown.indexOf(true) === i
      const last = shown.lastIndexOf(true) === i
      if (first !== wasFirst) classes.push(first ? leftEdge[level]!.edge : leftEdge[level]!.inner)
      if (last !== wasLast) classes.push(last ? rightEdge[level]!.edge : rightEdge[level]!.inner)
      wasFirst = first
      wasLast = last
    })
    return classes.join(' ')
  })
}

const rowHeights = { default: 'h-(--row-h)', compact: 'h-9 py-1.5 touch:h-(--row-h) touch:py-2.5' }
const skeletonWidths = ['w-2/5', 'w-1/2', 'w-1/3']
const SKELETON_ROWS = 5

const sticky = 'sticky top-(--sticky-top,var(--shell-top)) z-1 bg-surface'

const sortButton = cn(
  '-mx-1 -my-1 inline-flex min-h-6 min-w-6 cursor-pointer items-center gap-1 rounded-sm px-1 font-medium',
  'transition-colors hover:bg-hover hover:text-fg active:bg-press touch:-my-2 touch:min-h-11 touch:min-w-11',
  focusRing,
)

const clickableRow = 'cursor-pointer transition-colors hover:bg-hover active:bg-press has-[[data-row-open]:focus-visible]:bg-hover'

type Group<T> = { key: string; rows: T[] }

/** Groups in the order each first appears; rows sorted within their group, so groups never move. */
function arrange<T>(rows: readonly T[], groupBy: ((row: T) => string) | undefined, compare: ((a: T, b: T) => number) | null): Group<T>[] {
  const groups: Group<T>[] = []
  if (groupBy) {
    const byKey = new Map<string, T[]>()
    for (const row of rows) {
      const key = groupBy(row)
      const list = byKey.get(key)
      if (list) list.push(row)
      else {
        const fresh = [row]
        byKey.set(key, fresh)
        groups.push({ key, rows: fresh })
      }
    }
  } else {
    groups.push({ key: '', rows: [...rows] })
  }
  if (compare) for (const group of groups) group.rows.sort(compare)
  return groups
}

/** A group heading's words: the label on the left, the aside on the right, in line with the last column. */
function GroupHead<T>({
  group,
  label,
  aside,
}: {
  group: Group<T>
  label?: (group: string, rows: T[]) => React.ReactNode
  aside?: (group: string, rows: T[]) => React.ReactNode
}) {
  return (
    <>
      <span className="min-w-0">{label ? label(group.key, group.rows) : group.key}</span>
      {/* The space keeps the two apart in the name a screen reader reads; the flex layout ignores it. */}
      {aside ? (
        <>
          {' '}
          <span className="ml-auto shrink-0 tabular-nums">{aside(group.key, group.rows)}</span>
        </>
      ) : null}
    </>
  )
}

/**
 * The box a wide table scrolls in: a 24px fade on the side that has more, and it can be
 * scrolled from the keyboard. While the table fits, the box does not scroll at all, because a scroll box
 * would hold the sticky group headings inside it instead of under the page's toolbar.
 */
function ScrollBox({ labelledBy, children }: { labelledBy: string; children: React.ReactNode }) {
  const ref = React.useRef<HTMLDivElement | null>(null)
  const [view, setView] = React.useState({ measured: false, wide: false, left: false, right: false })
  const measure = React.useCallback(() => {
    const box = ref.current
    const table = box?.firstElementChild
    if (!box || !(table instanceof HTMLElement)) return
    const wide = table.offsetWidth > box.clientWidth + 1
    const left = wide && box.scrollLeft > 1
    const right = wide && box.scrollLeft + box.clientWidth < box.scrollWidth - 1
    setView((was) => (was.measured && was.wide === wide && was.left === left && was.right === right ? was : { measured: true, wide, left, right }))
  }, [])
  React.useEffect(() => {
    const box = ref.current
    if (!box || typeof ResizeObserver === 'undefined') return
    // The observer reports each element once as it starts, which is the first measure.
    const observer = new ResizeObserver(measure)
    observer.observe(box)
    if (box.firstElementChild) observer.observe(box.firstElementChild)
    return () => observer.disconnect()
  }, [measure])
  return (
    <div
      ref={ref}
      onScroll={measure}
      data-scrolls={view.wide ? '' : undefined}
      {...(view.wide ? { role: 'region', 'aria-labelledby': labelledBy, tabIndex: 0 } : null)}
      className={cn(
        '-mx-(--table-out)',
        // Until it is measured the box scrolls, so a wide table never pushes the page sideways.
        (!view.measured || view.wide) && 'overflow-x-auto',
        view.wide && focusRingInset,
        view.left && view.right && 'mask-x-from-[calc(100%-1.5rem)]',
        view.left && !view.right && 'mask-l-from-[calc(100%-1.5rem)]',
        !view.left && view.right && 'mask-r-from-[calc(100%-1.5rem)]',
      )}
    >
      {children}
    </div>
  )
}

function DataTableImpl<T>(
  {
    caption,
    columns,
    rows,
    rowKey,
    phone,
    rowProps,
    onRowClick,
    rowLabel,
    density = 'default',
    groupBy,
    groupLabel,
    groupAside,
    sort,
    defaultSort,
    onSortChange,
    loading,
    empty,
    error,
    ...hooks
  }: DataTableProps<T>,
  ref: React.ForwardedRef<HTMLDivElement>,
) {
  const isPhone = useIsPhone()
  const id = React.useId()
  const [ownSort, setOwnSort] = React.useState<DataTableSort | null>(defaultSort ?? null)
  const current = sort !== undefined ? sort : ownSort
  const sortBy = current ? columns.find((column) => column.key === current.column)?.sort : undefined
  const compare = sortBy && current ? (a: T, b: T) => (current.direction === 'descending' ? -sortBy(a, b) : sortBy(a, b)) : null
  const groups = arrange(rows, groupBy, compare)
  const keyOf = (row: T): React.Key => (typeof rowKey === 'function' ? rowKey(row) : (row[rowKey] as React.Key))
  const edges = edgeClasses(columns)
  const waiting = Boolean(loading) && rows.length === 0

  const frame = (content: React.ReactNode) => (
    <div ref={ref} data-datatable="" className={place} {...hooks}>
      {content}
    </div>
  )

  if (error) {
    return frame(
      <div className="p-(--table-in)">
        <ErrorState title={error.title} body={error.body} onRetry={error.onRetry} />
      </div>,
    )
  }
  if (rows.length === 0 && !loading && empty) {
    return frame(
      <div className="p-(--table-in)">
        <EmptyState title={empty.title} body={empty.body} action={empty.action} />
      </div>,
    )
  }

  if (isPhone && phone) {
    if (waiting) return frame(<SkeletonRows count={SKELETON_ROWS} className="px-(--table-in)" />)
    return frame(
      <div aria-busy={loading || undefined} className={cn('transition-opacity', loading && 'opacity-60')}>
        {groups.map((group, g) => {
          const headingId = `${id}-group-${g}`
          return (
            <React.Fragment key={group.key}>
              {groupBy ? (
                <div
                  id={headingId}
                  data-group-heading=""
                  className={cn(
                    sticky,
                    '-mx-(--table-out) flex items-baseline gap-3 border-y border-line px-(--card-pad) py-2 text-meta font-medium text-fg-2 first:border-t-0',
                  )}
                >
                  <GroupHead group={group} label={groupLabel} aside={groupAside} />
                </div>
              ) : null}
              <Rows aria-label={groupBy ? undefined : caption} aria-labelledby={groupBy ? headingId : undefined} className="px-(--table-in)">
                {group.rows.map((row) => (
                  <React.Fragment key={keyOf(row)}>{phone(row)}</React.Fragment>
                ))}
              </Rows>
            </React.Fragment>
          )
        })}
      </div>,
    )
  }

  const toggleSort = (column: string) => {
    const next: DataTableSort = {
      column,
      direction: current?.column === column && current.direction === 'ascending' ? 'descending' : 'ascending',
    }
    setOwnSort(next)
    onSortChange?.(next)
  }

  const openRow = (event: React.MouseEvent<HTMLTableRowElement>, row: T) => {
    const button = event.currentTarget.querySelector<HTMLButtonElement>('[data-row-open]')
    if (!button?.contains(event.target as Node)) {
      // A drag that selected text in the row is not a press.
      if (window.getSelection()?.isCollapsed === false) return
      // Focus goes to the row's button, so it comes back there when the opened thing closes.
      button?.focus({ preventScroll: true })
    }
    onRowClick?.(row)
  }

  const cellClass = (i: number, last: boolean) => {
    const column = columns[i]
    return cn('border-b border-line', rowHeights[density], edges[i], column?.from && fromClass[column.from], last && 'border-b-0')
  }
  const lastGroup = groups.length - 1

  return frame(
    <ScrollBox labelledBy={`${id}-caption`}>
      <table
        data-density={density}
        aria-busy={loading || undefined}
        className={cn('w-full border-separate border-spacing-0 text-left text-body text-fg tabular-nums transition-opacity', loading && !waiting && 'opacity-60')}
      >
        <caption id={`${id}-caption`} className="sr-only">
          {caption}
        </caption>
        <thead>
          <tr>
            {columns.map((column, i) => {
              const direction = current?.column === column.key && column.sort ? current.direction : undefined
              const label = column.headerHidden ? <span className="sr-only">{column.header}</span> : column.header
              const mark = column.sort ? (
                <Icon name={direction === 'ascending' ? 'arrow-up' : direction === 'descending' ? 'arrow-down' : 'arrow-up-down'} size={16} className={direction ? undefined : 'text-fg-3'} />
              ) : null
              return (
                <TH
                  key={column.key}
                  numeric={column.numeric}
                  aria-sort={direction}
                  className={cn('border-b border-line', !column.numeric && 'text-left', edges[i], column.from && fromClass[column.from])}
                >
                  {column.sort ? (
                    <button type="button" onClick={() => toggleSort(column.key)} className={sortButton}>
                      {/* On a numeric column the icon goes first, so the words line up with the numbers. */}
                      {column.numeric ? mark : null}
                      {label}
                      {column.numeric ? null : mark}
                    </button>
                  ) : (
                    label
                  )}
                </TH>
              )
            })}
          </tr>
        </thead>
        {waiting ? (
          <tbody>
            {Array.from({ length: SKELETON_ROWS }, (_, r) => (
              <tr key={r} aria-hidden="true">
                {columns.map((column, i) => (
                  <TD key={column.key} className={cellClass(i, r === SKELETON_ROWS - 1)}>
                    <Skeleton className={cn('h-4', column.numeric ? 'ml-auto w-14' : i === 0 ? skeletonWidths[r % 3] : 'w-3/5')} />
                  </TD>
                ))}
              </tr>
            ))}
          </tbody>
        ) : (
          groups.map((group, g) => (
            <tbody key={group.key}>
              {groupBy ? (
                <tr data-group-heading="">
                  <th
                    scope="rowgroup"
                    colSpan={columns.length}
                    className={cn(sticky, 'border-b border-line px-(--card-pad) py-2 text-left align-middle text-meta font-medium text-fg-2')}
                  >
                    <span className="flex items-baseline gap-3">
                      <GroupHead group={group} label={groupLabel} aside={groupAside} />
                    </span>
                  </th>
                </tr>
              ) : null}
              {group.rows.map((row, r) => {
                const last = g === lastGroup && r === group.rows.length - 1
                return (
                  <tr
                    key={keyOf(row)}
                    {...rowProps?.(row)}
                    data-clickable={onRowClick ? '' : undefined}
                    onClick={onRowClick ? (event) => openRow(event, row) : undefined}
                    className={onRowClick ? clickableRow : undefined}
                  >
                    {columns.map((column, i) => (
                      <TD key={column.key} numeric={column.numeric} className={cn(cellClass(i, last), onRowClick && i === 0 && 'relative')}>
                        {onRowClick && i === 0 ? (
                          // 24 high with a mouse; on touch its hit area is the whole cell, the full height of the row.
                          <button
                            type="button"
                            data-row-open=""
                            data-hit-area=""
                            aria-label={rowLabel?.(row)}
                            className={cn(
                              'block min-h-6 w-full cursor-pointer rounded-sm text-left',
                              "touch:after:absolute touch:after:inset-0 touch:after:content-['']",
                              focusRing,
                            )}
                          >
                            {column.cell(row)}
                          </button>
                        ) : (
                          column.cell(row)
                        )}
                      </TD>
                    ))}
                  </tr>
                )
              })}
            </tbody>
          ))
        )}
      </table>
    </ScrollBox>,
  )
}

/**
 * Records in columns: payments, holdings, a log. Header in sentence case, numbers right-aligned and
 * tabular, hairline rows; `onRowClick` makes each row open something, `groupBy` puts a heading row over
 * each group, and on a phone `phone` draws each record as a `Row`. A list of one-line things is `Rows`;
 * a table built by hand from parts is `Table`, `TR`, `TH`, `TD`. Place it in a `SheetSection`, a `Cell`,
 * a dialog or straight in a `Sheet`.
 */
export const DataTable = React.forwardRef(DataTableImpl) as <T>(
  props: DataTableProps<T> & { ref?: React.Ref<HTMLDivElement> },
) => React.ReactElement | null

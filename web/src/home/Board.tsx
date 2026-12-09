import { Sheet, Skeleton, SkeletonRows, cn } from '@homehub/sdk'
import { Fragment } from 'react'
import type { HTMLAttributes, ReactNode } from 'react'

/*
 * The Home board: one sheet ruled into cells. One column on a phone, two from md,
 * three from lg, where a wide widget takes two. The grid shows the line colour through 1px gaps, so
 * every pair of cells shares one hairline. Nothing is ever reordered to close a gap: from lg a row that
 * a widget leaves open ends in an empty surface cell; on md the narrow cell before the gap takes the
 * whole row instead, because half a row left empty there is a big hole.
 */

/** How much of a row a widget takes: `wide` is two of the three columns. */
export type CellSize = 'normal' | 'wide'

/** Where cells go: which ones take a full row on md, and the empty cells that close rows from lg. */
export type BoardPlan = {
  /** Per cell: true when it fills a whole md row (always for `wide`). */
  mdFull: boolean[]
  /** Key `i` is "before the cell at `i`"; the list's length is "after the last". Value: the open columns (of three). */
  lgFillers: Map<number, 1 | 2>
}

/**
 * Plans the board the way CSS grid places cells (never dense, so nothing moves): a cell that does not
 * fit what is left of a row starts the next one.
 */
export function planBoard(sizes: readonly CellSize[]): BoardPlan {
  const mdFull = sizes.map((size) => size === 'wide')
  let used = 0
  sizes.forEach((size, i) => {
    // A wide cell after a lone narrow one: the narrow one takes its row.
    if (used === 1 && size === 'wide') {
      mdFull[i - 1] = true
      used = 0
    }
    used = (used + (size === 'wide' ? 2 : 1)) % 2
  })
  if (used === 1) mdFull[sizes.length - 1] = true

  const lgFillers = new Map<number, 1 | 2>()
  used = 0
  sizes.forEach((size, i) => {
    const span = size === 'wide' ? 2 : 1
    if (used > 0 && used + span > 3) {
      lgFillers.set(i, (3 - used) as 1 | 2)
      used = 0
    }
    used = (used + span) % 3
  })
  if (used > 0) lgFillers.set(sizes.length, (3 - used) as 1 | 2)
  return { mdFull, lgFillers }
}

/** The span classes of a cell. lg keeps today's six-column grid (2 and 4), so saved layouts look the same. */
export function cellSpan(size: CellSize | undefined, mdFull: boolean): string {
  return cn(mdFull && 'md:col-span-2', size === 'wide' ? 'lg:col-span-4' : 'lg:col-span-2')
}

export type BoardCell = {
  key: string
  size: CellSize | undefined
  /** Draws the cell's `li` with these span classes. */
  render: (span: string) => ReactNode
}

/** The ruled board. Each cell draws its own `li`; the board places it and closes open rows. */
export function Board({ cells, ...props }: { cells: BoardCell[] } & Omit<HTMLAttributes<HTMLUListElement>, 'children' | 'className'>) {
  const plan = planBoard(cells.map((cell) => cell.size ?? 'normal'))
  const filler = (at: number) => {
    const open = plan.lgFillers.get(at)
    return open
      ? [<li key={`filler-${at}`} aria-hidden="true" data-board-filler="" className={cn('hidden bg-surface lg:block', open === 2 ? 'lg:col-span-4' : 'lg:col-span-2')} />]
      : []
  }
  return (
    <Sheet>
      <ul className="grid list-none grid-cols-1 gap-px bg-line p-0 md:grid-cols-2 lg:grid-cols-6" {...props}>
        {cells.flatMap((cell, i) => [
          ...filler(i),
          <Fragment key={cell.key}>{cell.render(cellSpan(cell.size, plan.mdFull[i] ?? false))}</Fragment>,
        ])}
        {filler(cells.length)}
      </ul>
    </Sheet>
  )
}

/** A cell's head and three rows in grey: the shape of a widget whose code or data is on its way. */
export function SkeletonCell({ span }: { span: string }) {
  return (
    <li className={cn('bg-surface p-(--card-pad)', span)}>
      <div className="mb-3.5 flex h-6 items-center gap-2">
        <Skeleton className="size-5 rounded-sm" />
        <Skeleton className="h-4 w-28" />
      </div>
      <SkeletonRows count={3} />
    </li>
  )
}

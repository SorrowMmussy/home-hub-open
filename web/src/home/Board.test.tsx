import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { Board, planBoard, type CellSize } from './Board'

const lg = (sizes: CellSize[]) => Object.fromEntries(planBoard(sizes).lgFillers)
const md = (sizes: CellSize[]) => planBoard(sizes).mdFull

describe('planBoard', () => {
  it('needs nothing for an empty board', () => {
    expect(planBoard([])).toEqual({ mdFull: [], lgFillers: new Map() })
  })

  it('from lg, closes an open row with an empty cell; a wide cell that does not fit starts the next row', () => {
    expect(lg(['normal'])).toEqual({ 1: 2 })
    expect(lg(['wide', 'normal'])).toEqual({})
    expect(lg(['normal', 'normal', 'normal'])).toEqual({})
    expect(lg(['normal', 'wide'])).toEqual({})
    expect(lg(['normal', 'normal', 'wide'])).toEqual({ 2: 1, 3: 1 })
  })

  it('on md, a narrow cell left alone in its row takes the whole row instead of leaving a hole', () => {
    expect(md(['normal'])).toEqual([true])
    expect(md(['normal', 'normal'])).toEqual([false, false])
    expect(md(['normal', 'wide', 'normal', 'normal'])).toEqual([true, true, false, false])
    expect(md(['wide', 'normal', 'normal', 'normal'])).toEqual([true, false, false, true])
  })

  it('never moves a cell: the demo Home', () => {
    const demo: CellSize[] = ['normal', 'wide', 'wide', 'normal', 'normal', 'wide', 'normal', 'normal', 'normal', 'normal', 'wide', 'wide']
    // lg rows: narrow + wide, wide + narrow, narrow + wide, three narrow, narrow + wide, wide alone.
    expect(lg(demo)).toEqual({ 12: 1 })
    expect(md(demo)).toEqual([true, true, true, false, false, true, false, false, false, false, true, true])
  })
})

describe('Board', () => {
  it('renders the cells in order, gives each its span, and hides the fillers from screen readers', () => {
    render(
      <Board
        aria-label="Widgets"
        cells={[
          { key: 'a', size: 'normal', render: (span) => <li className={span}>a</li> },
          { key: 'b', size: 'normal', render: (span) => <li className={span}>b</li> },
          { key: 'c', size: 'wide', render: (span) => <li className={span}>c</li> },
        ]}
      />,
    )
    const list = screen.getByRole('list', { name: 'Widgets' })
    expect([...list.children].map((li) => li.textContent || (li.hasAttribute('data-board-filler') ? '_' : '?'))).toEqual(['a', 'b', '_', 'c', '_'])
    expect(screen.getAllByRole('listitem').map((li) => li.textContent)).toEqual(['a', 'b', 'c'])
    expect(screen.getByText('c')).toHaveClass('md:col-span-2', 'lg:col-span-4')
    expect(screen.getByText('a')).not.toHaveClass('md:col-span-2')
  })
})

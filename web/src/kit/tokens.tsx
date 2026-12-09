import { Badge, Calm, Code, DataTable, Facts, Icon, Money, Row, Rows, STATES, Sheet, iconNames, type DataTableColumn, type StateName } from '@homehub/sdk'
import type * as React from 'react'
import { Family, Sample, Specimen, Specimens } from './gallery'

/*
 * Tokens (6.3 "States", 6.8 and 7.2): the colours with their names and jobs,
 * the type roles, radius, elevation, sizes, the state table and the icon registry. Colours are drawn
 * with `var(--name)`, so every theme shows its own values.
 */

/** `name` is the custom property (`--accent`): the bare word would read as a class name to the design check. */
type Swatch = { name: string; job: string }

const COLOURS: { label: string; note?: string; items: Swatch[] }[] = [
  {
    label: 'Surfaces and lines',
    items: [
      { name: '--bg', job: 'The page behind everything' },
      { name: '--surface', job: 'Sheets, cards, dialogs, menus, the dock' },
      { name: '--surface-2', job: 'Quiet fills: the segmented track, a neutral badge, a skeleton' },
      { name: '--line', job: 'Hairlines between sections, cells and rows. Decoration only' },
      { name: '--line-strong', job: 'The border of a button, a field, a checkbox, a chip' },
    ],
  },
  {
    label: 'Text',
    note: 'Never a text colour with an opacity: use the next one down.',
    items: [
      { name: '--fg', job: 'Main text, titles, values' },
      { name: '--fg-2', job: 'Secondary text: descriptions, labels' },
      { name: '--fg-3', job: 'Meta text, placeholders, icons at rest' },
    ],
  },
  {
    label: 'Accent',
    note: 'The one main action, where you are, and links. Text on a tint wears the ink.',
    items: [
      { name: '--accent', job: 'The main button, a selected mark, the focus outline' },
      { name: '--accent-hover', job: 'The main button under the pointer' },
      { name: '--accent-fg', job: 'Text on an accent fill' },
      { name: '--accent-soft', job: 'A selected row or chip, an accent badge' },
      { name: '--accent-ink', job: 'Links, and accent text on any fill' },
    ],
  },
  {
    label: 'Good',
    items: [
      { name: '--in', job: 'Marks only: an icon, a dot, a bar' },
      { name: '--in-soft', job: 'The fill of a good badge or notice' },
      { name: '--in-ink', job: 'Good text: money in, on track' },
    ],
  },
  {
    label: 'Needs attention',
    items: [
      { name: '--warn', job: 'Marks only: an icon, a dot, a bar' },
      { name: '--warn-soft', job: 'The fill of a warning badge or notice' },
      { name: '--warn-ink', job: 'Warning text' },
    ],
  },
  {
    label: 'Problem',
    note: 'Red means something is wrong. Spending is not red.',
    items: [
      { name: '--out', job: 'Marks only, and the fill of the one danger button' },
      { name: '--out-soft', job: 'The fill of an error badge or notice' },
      { name: '--out-ink', job: 'Error text' },
      { name: '--out-fg', job: 'Text on a solid out fill' },
    ],
  },
  {
    label: 'Layers',
    note: 'Painted over any surface, so a hovered row works on every fill.',
    items: [
      { name: '--hover', job: 'A row, a ghost button, a menu item under the pointer' },
      { name: '--press', job: 'Pressed. No scale' },
      { name: '--ring', job: 'The focus outline: 2px wide, 2px away' },
      { name: '--track', job: 'The empty part of a meter or a progress bar' },
      { name: '--scrim', job: 'Behind a dialog' },
    ],
  },
]

function Paint({ name }: { name: string }) {
  // A layer is see-through, so it is shown over the sheet it would sit on.
  return <span aria-hidden="true" className="block size-10 rounded-lg border border-line" style={{ background: `var(${name})` }} />
}

function ColourList({ items }: { items: Swatch[] }) {
  return (
    <Rows>
      {items.map((item) => (
        <Row key={item.name} leading={<Paint name={item.name} />} title={<Code>{item.name.slice(2)}</Code>} description={item.job} />
      ))}
    </Rows>
  )
}

const TYPE: { role: string; className: string; size: string; use: string; sample: React.ReactNode }[] = [
  { role: 'Display', className: 'text-display', size: '48 / 52, phone 40 / 44, 600', use: 'The one hero number of a page', sample: <Money cents={128400} whole /> },
  { role: 'Figure', className: 'text-figure', size: '28 / 32, 600', use: "A widget's main number", sample: <Money cents={6940200} whole /> },
  { role: 'Title', className: 'text-title', size: '24 / 30, phone 22 / 28, 600', use: "Page title, the open item's title", sample: 'Payments' },
  { role: 'Heading', className: 'text-heading', size: '18 / 24, 600', use: 'Section title on a page or in a sheet', sample: 'Where it went' },
  { role: 'Lead', className: 'text-lead', size: '17 / 26', use: 'One intro sentence under a page title', sample: 'Ana asked for an answer about the trip budget.' },
  { role: 'Body', className: 'text-body', size: '15 / 22', use: 'Default text, rows, buttons, fields', sample: 'Music family plan renews on Friday 4 December.' },
  { role: 'Meta', className: 'text-meta', size: '13 / 18', use: 'Meta line, table header, field label, help text', sample: 'Asked 2 hours ago by Ben' },
  { role: 'Micro', className: 'text-micro', size: '12 / 16', use: 'Badge, count, axis label, keyboard key', sample: 'Dec 2026' },
]

const RADII: { className: string; value: string; use: string }[] = [
  { className: 'rounded-sm', value: '4px', use: 'Checkbox, keyboard key, the data end of a bar' },
  { className: 'rounded-md', value: '6px', use: 'Small button, badge, thumbnail' },
  { className: 'rounded-lg', value: '8px', use: 'Button, field, notice, option, menu item' },
  { className: 'rounded-xl', value: '12px', use: 'Sheet, card, dialog, menu, toast' },
  { className: 'rounded-2xl', value: '16px', use: 'Top corners of a bottom sheet on a phone' },
  { className: 'rounded-full', value: 'Fully round', use: 'Chip, count, avatar, dot, switch' },
]

const ELEVATION: { className: string; name: string; use: string }[] = [
  { className: '', name: 'None', use: 'Everything that is part of the page: sheets, cells, rows, the sidebar' },
  { className: 'shadow-elev-1', name: 'elev-1', use: 'A sticky bar that content scrolls under; a widget while it is dragged' },
  { className: 'shadow-elev-2', name: 'elev-2', use: 'Menu, popover, tooltip, toast' },
  { className: 'shadow-elev-3', name: 'elev-3', use: 'Dialog, bottom sheet' },
]

const SIZES = [
  { label: <Code>--control-h</Code>, value: '36 with a mouse, 44 on touch: buttons and fields' },
  { label: <Code>--row-h</Code>, value: '48: the smallest list row' },
  { label: <Code>--card-pad</Code>, value: '20, 16 on a phone: inside a cell, a sheet section, a dialog' },
  { label: <Code>--grid-gap</Code>, value: '16, 12 on a phone: between separate sheets' },
  { label: <Code>--page-x</Code>, value: '32, 16 on a phone: the page side padding' },
  { label: <Code>--page-max</Code>, value: '1200: the widest content' },
]

const MEANS: Record<StateName, string> = {
  ok: 'Fine, done, working',
  warning: 'Needs a look, close to a limit',
  error: 'Failed, down, broken',
  waiting: 'Waiting for the person, or for something else first',
  info: 'For information',
  unknown: 'Unknown, no report',
  scheduled: 'Not yet, not due',
}

const WORDS: Record<StateName, string> = {
  ok: 'Done',
  warning: 'Close to the limit',
  error: 'Failed',
  waiting: 'Needs approval',
  info: 'New',
  unknown: 'No report',
  scheduled: 'Due Friday',
}

const COLOUR_NAME = { in: 'in', warn: 'warn', out: 'out', accent: 'accent', neutral: 'fg-3' } as const

type StateRow = { name: StateName }
const STATE_ROWS: StateRow[] = (Object.keys(STATES) as StateName[]).map((name) => ({ name }))

const STATE_COLUMNS: DataTableColumn<StateRow>[] = [
  { key: 'badge', header: 'Looks', cell: (row) => <Badge state={row.name}>{WORDS[row.name]}</Badge> },
  { key: 'name', header: 'State', cell: (row) => <Code>{row.name}</Code> },
  {
    key: 'icon',
    header: 'Icon',
    from: 'md',
    cell: (row) => (
      <span className="inline-flex items-center gap-2 text-fg-2">
        <Icon name={STATES[row.name].icon} size={16} />
        <span className="text-meta">{STATES[row.name].icon}</span>
      </span>
    ),
  },
  { key: 'colour', header: 'Colour', from: 'md', cell: (row) => <Code>{COLOUR_NAME[STATES[row.name].tone]}</Code> },
  { key: 'means', header: 'Means', from: 'lg', cell: (row) => <span className="text-fg-2">{MEANS[row.name]}</span> },
  {
    key: 'calm',
    header: 'Inside Calm',
    cell: (row) => (
      <Calm>
        <Badge state={row.name}>{WORDS[row.name]}</Badge>
      </Calm>
    ),
  },
]

const CHART_COLOURS: { name: string; job: string }[] = [
  { name: 'viz-1', job: 'Series 1. Money in' },
  { name: 'viz-2', job: 'Series 2. Money out' },
  { name: 'viz-3', job: 'Series 3. Invested' },
  { name: 'viz-4', job: 'Series 4' },
  { name: 'viz-5', job: 'Series 5' },
  { name: 'viz-6', job: 'Series 6' },
  { name: 'viz-7', job: 'Series 7' },
  { name: 'viz-8', job: 'Series 8' },
  { name: 'viz-other', job: 'The "Other" part, always last' },
]

const RAMP = ['viz-seq-1', 'viz-seq-2', 'viz-seq-3', 'viz-seq-4', 'viz-seq-5']
const INCOME = ['viz-in-1', 'viz-in-2', 'viz-in-3']

function Bar({ name }: { name: string }) {
  return <span aria-hidden="true" className="block h-6 rounded-sm" style={{ background: `var(--${name})` }} />
}

function Names({ children }: { children: React.ReactNode }) {
  return <div className="flex flex-wrap gap-x-3 gap-y-1">{children}</div>
}

export function TokensFamily() {
  return (
    <Family id="tokens" aside="Read from the theme, so every theme and both modes keep working">
      <Sheet>
        <Sample
          id="colours"
          title="Colours"
          about="Each theme sets the plain tokens; the soft, ink and layer tokens are mixed from them. Colour marks a state, the one main action and where you are. Nothing else."
        >
          <Specimens columns={2}>
            {COLOURS.map((group) => (
              <Specimen key={group.label} label={group.label} note={group.note} stack>
                <ColourList items={group.items} />
              </Specimen>
            ))}
          </Specimens>
        </Sample>

        <Sample id="type" title="Type roles" about="One typeface, Funnel Sans. A role sets size, line height, weight and tracking together: write the role class and nothing else.">
          <Rows>
            {TYPE.map((role) => (
              <li key={role.role} className="grid gap-x-8 gap-y-1 py-4 md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] md:items-center">
                <p className={`${role.className} min-w-0 text-fg`}>{role.sample}</p>
                <div className="flex flex-col gap-0.5">
                  <Names>
                    <span className="font-medium text-fg">{role.role}</span>
                    <Code>{role.className}</Code>
                  </Names>
                  <span className="text-meta text-fg-3">{`${role.size}. ${role.use}`}</span>
                </div>
              </li>
            ))}
          </Rows>
          <div className="mt-6">
            <Specimen label="Weights: 400 for text, 500 for emphasis, 600 for headings and figures" note="Nothing lighter, nothing heavier, no italics for emphasis.">
              <span className="text-body text-fg">Regular 400</span>
              <span className="text-body font-medium text-fg">Medium 500</span>
              <span className="text-body font-semibold text-fg">Semibold 600</span>
            </Specimen>
          </div>
        </Sample>

        <Sample id="radius" title="Radius" about="Five steps, each with a fixed job. A thing inside a rounded thing has a smaller radius than its parent.">
          <Specimens columns={3}>
            {RADII.map((radius) => (
              <Specimen key={radius.className} label={<Code>{radius.className}</Code>} note={`${radius.value}. ${radius.use}`}>
                <span aria-hidden="true" className={`block h-12 w-20 border border-line-strong bg-surface-2 ${radius.className}`} />
              </Specimen>
            ))}
          </Specimens>
        </Sample>

        <Sample id="elevation" title="Elevation" about="Depth comes from lines. Shadows mean that a thing floats above the page, and nothing else.">
          <Specimens columns={4}>
            {ELEVATION.map((level) => (
              <Specimen key={level.name} label={level.className ? <Code>{level.className}</Code> : level.name} note={level.use}>
                <span aria-hidden="true" className={`block h-16 w-full max-w-48 rounded-xl border border-line bg-surface ${level.className}`} />
              </Specimen>
            ))}
          </Specimens>
        </Sample>

        <Sample id="sizes" title="Sizes" about="Use the variables instead of typing a number, so the phone and touch sizes follow by themselves.">
          <Facts items={SIZES} />
        </Sample>

        <Sample
          id="states"
          title="States"
          about="One icon and one colour per state, the same in every module, always beside a word. Badge, Notice, StatusDot, a tab's mark and a field's error read this table. Inside Calm the error state takes the warning look."
        >
          <DataTable
            caption="The states of the kit"
            columns={STATE_COLUMNS}
            rows={STATE_ROWS}
            rowKey="name"
            density="compact"
            phone={(row) => (
              <Row
                title={<Badge state={row.name}>{WORDS[row.name]}</Badge>}
                description={
                  <>
                    <Code>{row.name}</Code> {MEANS[row.name]}
                  </>
                }
                value={
                  <span className="inline-flex items-center gap-2 text-meta text-fg-3">
                    Calm
                    <Calm>
                      <Badge state={row.name}>{WORDS[row.name]}</Badge>
                    </Calm>
                  </span>
                }
              />
            )}
          />
        </Sample>

        <Sample
          id="chart-colours"
          title="Chart colours"
          about="For chart marks only, never for text. Assign series in order and never skip; a colour belongs to the thing it shows, so a filter does not repaint the rest."
        >
          <Specimens columns={3}>
            <Specimen label="Series, in order" stack>
              <ul className="flex flex-col gap-2">
                {CHART_COLOURS.map((colour) => (
                  <li key={colour.name} className="grid grid-cols-[4rem_minmax(0,1fr)] items-center gap-3">
                    <Bar name={colour.name} />
                    <Names>
                      <Code>{colour.name}</Code>
                      <span className="text-meta text-fg-3">{colour.job}</span>
                    </Names>
                  </li>
                ))}
              </ul>
            </Specimen>
            <Specimen label="Ordered steps, weak to strong" note="For zones, weeks, anything with an order." stack>
              <div className="grid grid-cols-5 gap-0.5">
                {RAMP.map((name) => (
                  <Bar key={name} name={name} />
                ))}
              </div>
              <Names>
                {RAMP.map((name) => (
                  <Code key={name}>{name}</Code>
                ))}
              </Names>
            </Specimen>
            <Specimen label="Income sources" note="Kept for the Budget charts that use them." stack>
              <div className="grid grid-cols-3 gap-0.5">
                {INCOME.map((name) => (
                  <Bar key={name} name={name} />
                ))}
              </div>
              <Names>
                {INCOME.map((name) => (
                  <Code key={name}>{name}</Code>
                ))}
              </Names>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="icons"
          title="Icons"
          about="Lucide, one stroke, at 20px by default, 16px in small things and 24px in the dock and an empty state. An icon takes the colour of its text. Every name below works in Icon, a nav entry and a widget."
        >
          <ul className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3 md:grid-cols-4 xl:grid-cols-6">
            {iconNames.map((name) => (
              <li key={name} className="flex min-w-0 items-center gap-2.5 text-fg-2">
                <Icon name={name} />
                <span className="min-w-0 break-words text-meta">{name}</span>
              </li>
            ))}
          </ul>
        </Sample>
      </Sheet>
    </Family>
  )
}

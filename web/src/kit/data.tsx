import {
  Badge,
  Button,
  Calm,
  Checkbox,
  Code,
  CopyField,
  Count,
  DataTable,
  Delta,
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  Disclosure,
  Facts,
  Field,
  Icon,
  IconButton,
  Input,
  Kbd,
  Menu,
  MenuItem,
  MetaList,
  Meter,
  Money,
  Notice,
  NumberField,
  Private,
  Row,
  Rows,
  Segmented,
  Sheet,
  Stat,
  StatusDot,
  Switch,
  TBody,
  TD,
  TH,
  THead,
  TR,
  Table,
  formatDate,
  toast,
  usePresentMode,
  usePrivateText,
  type DataTableColumn,
  type DataTableSort,
} from '@homehub/sdk'
import * as React from 'react'
import { Family, Sample, Specimen, Specimens } from './gallery'

/*
 * Text and data: figures, money and the mask of Present mode, facts, rows, tables,
 * badges, counts, meters and the things that fold away. All values are made up and fixed.
 */

/* ---------- Money ---------- */

const MONEY: { call: string; node: React.ReactNode; note: string }[] = [
  { call: '<Money cents={128450} />', node: <Money cents={128450} />, note: 'Cents by default' },
  { call: '<Money cents={128450} whole />', node: <Money cents={128450} whole />, note: 'Tiles, totals and chart values' },
  { call: "<Money cents={211600} whole sign='always' />", node: <Money cents={211600} whole sign="always" />, note: 'A change, with its plus' },
  { call: '<Money cents={-21240} />', node: <Money cents={-21240} />, note: 'A real minus sign' },
  { call: "<Money cents={-21240} sign='never' />", node: <Money cents={-21240} sign="never" />, note: 'Where a column already says "Spent"' },
  { call: '<Money cents={-40} whole />', node: <Money cents={-40} whole />, note: 'The sign is decided after rounding' },
  { call: "<Money amount={182.34} currency='USD' />", node: <Money amount={182.34} currency="USD" />, note: 'Major units, another currency' },
  { call: "<Money amount={182.34} currency='USD' symbol='short' />", node: <Money amount={182.34} currency="USD" symbol="short" />, note: 'On a page where every price is in dollars' },
]

/* ---------- Present mode ---------- */

function PresentBlock() {
  const present = usePresentMode()
  const hide = usePrivateText()
  const [amount, setAmount] = React.useState('1250.00')
  const [weight, setWeight] = React.useState<number | null>(75.8)
  return (
    <>
      <Notice tone="info" title={present.on ? 'Present mode is on' : 'Present mode is off'}>
        {present.on
          ? 'Every amount below is hidden and left out of the page. A tap on a hidden amount shows it for about 3 seconds.'
          : 'Turn it on with the eye button in the page header, or Shift+P, and every amount below is hidden.'}
      </Notice>
      <div className="mt-6">
        <Specimens columns={3}>
          <Specimen label="Money and Stat" note="A tap on the mask shows one amount for about 3 seconds.">
            <Stat label="Spent in December" value={<Money cents={128400} whole />} />
          </Specimen>
          <Specimen label="Private, for things that are not money" note="Counts, company codes, account digits.">
            <span className="text-body text-fg">
              <Private>12.5 shares</Private> in the account ending <Private>0000</Private>
            </span>
          </Specimen>
          <Specimen label="A sentence through usePrivateText" note="For a name, a valueText or a toast.">
            <span className="text-body text-fg">{hide('€1,284 of €2,985')}</span>
          </Specimen>
          <Specimen label="A private meter" note="The fill is not drawn; the words are masked.">
            <div className="w-full max-w-sm">
              <Meter label="Plan" value={1284} max={2985} valueText={hide('€1,284 of €2,985')} private />
            </div>
          </Specimen>
          <Specimen label="An amount field" note="Shows the mask until it has focus." stack>
            <Field label="Monthly budget">
              <Input private inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} />
            </Field>
          </Specimen>
          <Specimen label="A private number field" stack>
            <NumberField label="Weight" value={weight} onValueChange={setWeight} step={0.1} unit="kg" private />
          </Specimen>
          <Specimen label="Inside a clickable row" note="The mask is plain text there: a button cannot sit inside another." wide stack>
            <Rows>
              <Row title="Groceries" description="31 payments" value={<Money cents={41200} whole />} href="#data-table" />
            </Rows>
          </Specimen>
        </Specimens>
      </div>
    </>
  )
}

/* ---------- Rows ---------- */

function RowsSample() {
  const [milk, setMilk] = React.useState(true)
  const [bread, setBread] = React.useState(false)
  const [summary, setSummary] = React.useState(true)
  return (
    <Specimens columns={2}>
      <Specimen label="Plain rows: a leading icon, a description and a value" stack>
        <Rows>
          <Row leading={<Icon name="repeat" />} title="Music family plan" description="Renews Fri 4 Dec" value={<Money cents={1799} />} />
          <Row leading={<Icon name="repeat" />} title="Home internet" description="Renews Tue 15 Dec" value={<Money cents={2490} />} />
          <Row
            leading={<Icon name="receipt" />}
            title="A long title wraps onto a second line and the value never shortens"
            value={<Money cents={128450} />}
            below={<MetaList items={['Budget', '2 hours ago', 'Ana']} />}
          />
        </Rows>
      </Specimen>
      <Specimen label="Rows that navigate, open in place or leave the Hub" note="A chevron at the end means it opens. External opens a new tab." stack>
        <Rows>
          <Row title="Payments" description="Goes to the table sample" value="48" href="#data-table" />
          <Row title="Music family plan" description="Opens in place" onClick={() => toast({ title: 'Music family plan opened' })} />
          <Row title="Lucide icons" description="The icon set the Hub uses" href="https://lucide.dev/icons/" external />
        </Rows>
      </Specimen>
      <Specimen label="Rows with their own controls" note="The row is not clickable itself; the title may be a link." stack>
        <Rows>
          <Row
            title="Budget for the Lisbon trip"
            titleHref="#split"
            description="Ana asked 2 hours ago"
            action={
              <>
                <Button variant="secondary" size="sm" onClick={() => toast({ title: 'Answer sent' })}>
                  Answer
                </Button>
                <Menu trigger={<IconButton icon="ellipsis" label="More for Budget for the Lisbon trip" size="sm" />}>
                  <MenuItem icon="alarm-clock" onSelect={() => toast({ title: 'Snoozed for 1 day' })}>
                    Snooze 1 day
                  </MenuItem>
                  <MenuItem icon="x" onSelect={() => toast({ title: 'Marked as not needed' })}>
                    Not needed
                  </MenuItem>
                </Menu>
              </>
            }
          />
          <Row title="Home DNS resolver" description="Stopped answering at 06:10" value={<Badge state="error">Down</Badge>} />
          <Row title="Backup of the photos" description="Last run Tue 1 Dec" value={<Badge state="ok">Working</Badge>} />
        </Rows>
      </Specimen>
      <Specimen label="A checkbox or a switch that the row labels" note="A tap anywhere on the row ticks it." stack>
        <Rows>
          <Row leading={<Checkbox checked={milk} onChange={(e) => setMilk(e.target.checked)} />} title="Milk" description="2 litres" />
          <Row leading={<Checkbox checked={bread} onChange={(e) => setBread(e.target.checked)} />} title="Rye bread" />
          <Row leading={<Switch checked={summary} onChange={(e) => setSummary(e.target.checked)} />} title="Weekly summary" description="Sent on Monday morning" />
        </Rows>
      </Specimen>
      <Specimen label="Large rows, for lists used on the move" note="64px: a shopping list in the shop, sets in the gym." wide stack>
        <Rows size="lg">
          <Row leading={<Icon name="shopping-bag" />} title="Apples" description="1 kg" value={<Money cents={240} />} />
          <Row leading={<Icon name="shopping-bag" />} title="Oat milk" description="2 cartons" value={<Money cents={398} />} />
        </Rows>
      </Specimen>
    </Specimens>
  )
}

/* ---------- DataTable ---------- */

type Payment = { id: string; day: string; payee: string; note: string; category: string; account: string; cents: number }

const PAYMENTS: Payment[] = [
  { id: 'p1', day: '2026-12-02', payee: 'Corner Shop', note: 'Card payment', category: 'Groceries', account: 'Example Bank, ends 0000', cents: -4312 },
  { id: 'p2', day: '2026-12-02', payee: 'Example Music', note: 'Monthly', category: 'Subscriptions', account: 'Card, ends 1111', cents: -1799 },
  { id: 'p3', day: '2026-12-02', payee: 'Ana', note: 'Cinema tickets', category: 'Transfer', account: 'Example Bank, ends 0000', cents: 1200 },
  { id: 'p4', day: '2026-12-01', payee: 'Fuel Stop', note: 'Fuel', category: 'Transport', account: 'Card, ends 1111', cents: -6150 },
  { id: 'p5', day: '2026-12-01', payee: 'Northwind', note: 'Salary for November', category: 'Salary', account: 'Example Bank, ends 0000', cents: 200000 },
  { id: 'p6', day: '2026-12-01', payee: 'Market', note: 'Card payment', category: 'Groceries', account: 'Card, ends 1111', cents: -2875 },
  { id: 'p7', day: '2026-11-30', payee: 'City Power', note: 'Electricity for November', category: 'Home', account: 'Example Bank, ends 0000', cents: -8940 },
]

function Amount({ cents }: { cents: number }) {
  // Money in is a gain and wears the good ink; money out stays plain (spending is not red).
  return (
    <span className={cents > 0 ? 'text-in-ink' : undefined}>
      <Money cents={cents} sign={cents > 0 ? 'always' : 'auto'} />
    </span>
  )
}

const PAYMENT_COLUMNS: DataTableColumn<Payment>[] = [
  { key: 'payee', header: 'Payee', sort: (a, b) => a.payee.localeCompare(b.payee), cell: (row) => <span className="font-medium">{row.payee}</span> },
  { key: 'note', header: 'Note', from: 'xl', cell: (row) => <span className="text-fg-2">{row.note}</span> },
  { key: 'category', header: 'Category', from: 'md', cell: (row) => row.category },
  { key: 'account', header: 'Account', from: 'lg', cell: (row) => <span className="text-fg-2">{row.account}</span> },
  { key: 'amount', header: 'Amount', numeric: true, sort: (a, b) => a.cents - b.cents, cell: (row) => <Amount cents={row.cents} /> },
]

type TableState = 'rows' | 'loading' | 'empty' | 'error'

function DataTableSample() {
  const [state, setState] = React.useState<TableState>('rows')
  const [density, setDensity] = React.useState<'default' | 'compact'>('default')
  const [grouped, setGrouped] = React.useState('day')
  const [sort, setSort] = React.useState<DataTableSort | null>(null)
  const [open, setOpen] = React.useState<Payment | null>(null)
  const rows = state === 'rows' ? PAYMENTS : []
  return (
    <>
      <div className="mb-5 flex flex-wrap items-center gap-x-4 gap-y-3">
        <Segmented
          label="What the table shows"
          value={state}
          onValueChange={setState}
          options={[
            { value: 'rows', label: 'Rows' },
            { value: 'loading', label: 'Loading' },
            { value: 'empty', label: 'Empty' },
            { value: 'error', label: 'Error' },
          ]}
        />
        <Segmented
          label="Density"
          value={density}
          onValueChange={setDensity}
          options={[
            { value: 'default', label: 'Default' },
            { value: 'compact', label: 'Compact' },
          ]}
        />
        <Segmented
          label="Groups"
          value={grouped}
          onValueChange={setGrouped}
          options={[
            { value: 'day', label: 'By day' },
            { value: 'none', label: 'No groups' },
          ]}
        />
      </div>
      <DataTable
        caption="Payments"
        columns={PAYMENT_COLUMNS}
        rows={rows}
        rowKey="id"
        density={density}
        loading={state === 'loading'}
        empty={state === 'empty' ? { title: 'No payments in December', body: 'Import a statement to see them here.', action: <Button variant="secondary">Import statement</Button> } : undefined}
        error={state === 'error' ? { title: "Couldn't load payments", body: 'Check the connection and try again.', onRetry: () => setState('rows') } : undefined}
        groupBy={grouped === 'day' ? (row) => row.day : undefined}
        groupLabel={(day) => formatDate(day, 'day')}
        groupAside={(_, group) => (
          <>
            net <Money cents={group.reduce((sum, row) => sum + row.cents, 0)} sign="always" />
          </>
        )}
        sort={sort}
        onSortChange={setSort}
        onRowClick={setOpen}
        rowLabel={(row) => `${row.payee}, ${formatDate(row.day, 'day')}`}
        rowProps={(row) => ({ 'data-payment': row.id })}
        phone={(row) => <Row title={row.payee} description={row.category} value={<Amount cents={row.cents} />} onClick={() => setOpen(row)} data-payment={row.id} />}
      />
      <Dialog open={open !== null} onOpenChange={(next) => (next ? undefined : setOpen(null))}>
        {open ? (
          <DialogContent title={open.payee} size="sm">
            <Facts
              items={[
                { label: 'Date', value: formatDate(open.day, 'long') },
                { label: 'Amount', value: <Amount cents={open.cents} /> },
                { label: 'Category', value: open.category },
                { label: 'Account', value: open.account },
                { label: 'Note', value: open.note },
              ]}
            />
            <DialogActions>
              <DialogClose asChild>
                <Button variant="secondary">Close</Button>
              </DialogClose>
            </DialogActions>
          </DialogContent>
        ) : null}
      </Dialog>
    </>
  )
}

/* ---------- Disclosure ---------- */

function DisclosureSample() {
  const [open, setOpen] = React.useState(false)
  return (
    <>
      <div className="mb-3">
        <Button variant="secondary" size="sm" onClick={() => setOpen(!open)}>
          {open ? 'Close the bills row from here' : 'Open the bills row from here'}
        </Button>
      </div>
      <ul className="flex flex-col divide-y divide-line">
        <li>
          <Disclosure title="Answered" count={2} aside="this week">
            <Rows>
              <Row title="Gift for Ben" description="Answered on Mon 30 Nov" />
              <Row title="Weekend in Lisbon" description="Answered on Sun 29 Nov" />
            </Rows>
          </Disclosure>
        </li>
        <li>
          <Disclosure
            leading={<Icon name="receipt" />}
            title="Bills"
            description="Electricity, water and the home internet, paid from the shared account every month on the 15th"
            value={<Money cents={21430} />}
            open={open}
            onOpenChange={setOpen}
          >
            <Facts
              items={[
                { label: 'Electricity', value: <Money cents={8940} /> },
                { label: 'Water', value: <Money cents={4000} /> },
                { label: 'Internet', value: <Money cents={2490} /> },
                { label: 'Heating', value: undefined },
              ]}
            />
          </Disclosure>
        </li>
        <li>
          <Disclosure
            leading={<Icon name="piggy-bank" />}
            title="New bikes"
            below={<MetaList items={['Example Bank', '4 months left']} />}
            action={
              <Menu trigger={<IconButton icon="ellipsis" label="More for New bikes" size="sm" />}>
                <MenuItem icon="pencil" onSelect={() => toast({ title: 'New bikes renamed' })}>
                  Rename
                </MenuItem>
              </Menu>
            }
            defaultOpen
          >
            <p className="text-body text-fg-2">Opened by default. Several rows may be open at once.</p>
          </Disclosure>
        </li>
      </ul>
    </>
  )
}

export function DataFamily() {
  const hide = usePrivateText()
  return (
    <Family id="text-and-data" aside="How the Hub writes a number, a state, a list and a fact">
      <Sheet>
        <Sample
          id="stat"
          title="Stat"
          about="A label above and its number below. Hero is the one big number of a page, md a widget's main number, sm a small one in a row of stats. A tone colours the value and needs a word or a sign too."
        >
          <Specimens columns={3}>
            <Specimen label="Hero, one per page" wide>
              <Stat
                size="hero"
                label="Spent in December"
                value={<Money cents={128400} whole />}
                note={
                  <>
                    <Delta direction="down" tone="in">
                      <Money cents={21200} whole /> less
                    </Delta>{' '}
                    than at this point in November
                  </>
                }
              />
            </Specimen>
            <Specimen label="Md, a widget's number">
              <Stat label="Net worth" value={<Money cents={6940200} whole />} note="Up 4% since June" />
            </Specimen>
            <Specimen label="Sm, in a row of stats">
              <div className="flex flex-wrap gap-x-8 gap-y-4">
                <Stat size="sm" label="Income" value={<Money cents={340000} whole />} />
                <Stat size="sm" label="Net" tone="in" value={<Money cents={211600} whole sign="always" />} />
                <Stat size="sm" label="Savings rate" value="62%" />
              </div>
            </Specimen>
            <Specimen label="Tones: good, needs attention, problem">
              <div className="flex flex-wrap gap-x-8 gap-y-4">
                <Stat size="sm" label="Net" tone="in" value={<Money cents={211600} whole sign="always" />} />
                <Stat
                  size="sm"
                  label="Left"
                  tone="warn"
                  value={
                    <>
                      <Money cents={4800} whole /> left
                    </>
                  }
                />
                <Stat
                  size="sm"
                  label="Plan"
                  tone="out"
                  value={
                    <>
                      <Money cents={34000} whole /> over
                    </>
                  }
                />
              </div>
            </Specimen>
            <Specimen label="Label hidden" note="The cell's own title already says it; screen readers still hear it.">
              <Stat label="Net worth" labelHidden value={<Money cents={6940200} whole />} />
            </Specimen>
            <Specimen label="Inside Calm" note="Problem takes the warning ink.">
              <Calm>
                <Stat
                  size="sm"
                  label="Plan"
                  tone="out"
                  value={
                    <>
                      <Money cents={34000} whole /> over
                    </>
                  }
                />
              </Calm>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="delta"
          title="Delta"
          about="A change in words with an icon, never an arrow character or a bare percentage. The direction says up or down, the tone says good or bad; they are independent."
        >
          <Specimens columns={3}>
            <Specimen label="Down and good (spending fell)">
              <Delta direction="down" tone="in">
                <Money cents={21200} whole /> less
              </Delta>
            </Specimen>
            <Specimen label="Up and bad">
              <Delta direction="up" tone="out">
                <Money cents={34000} whole /> more
              </Delta>
            </Specimen>
            <Specimen label="Up and needs a look">
              <Delta direction="up" tone="warn">
                3 more than planned
              </Delta>
            </Specimen>
            <Specimen label="Neither good nor bad (neutral)">
              <Delta direction="up">0.4 kg more</Delta>
            </Specimen>
            <Specimen label="No change">
              <Delta direction="flat">Same as November</Delta>
            </Specimen>
            <Specimen label="Inside Calm">
              <Calm>
                <Delta direction="up" tone="out">
                  2 sessions behind
                </Delta>
              </Calm>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="money"
          title="Money"
          about="The one way the Hub writes money. It takes cents or amount, never both, so no call site multiplies by 100. Never red for a normal expense. It hides itself in Present mode."
        >
          <Rows>
            {MONEY.map((item) => (
              <Row key={item.call} title={<Code>{item.call}</Code>} description={item.note} value={item.node} />
            ))}
          </Rows>
        </Sample>

        <Sample
          id="private"
          title="Private and Present mode"
          about="Present mode is one switch for the whole Hub. Money and Private hide their values while it is on and leave them out of the page entirely: not in text, not in a title, not in a name. The mask is four dots under a patch of drifting dots; with reduced motion the patch stands still."
        >
          <PresentBlock />
        </Sample>

        <Sample id="meta-list" title="MetaList" about="Several short facts on one line, split by space and a hairline, never by a dot character. At most four. A sentence is written as a sentence.">
          <Specimens columns={2}>
            <Specimen label="Three facts">
              <MetaList items={['Family dashboard', 'asked 2 hours ago', <Money key="cost" cents={1400} whole />]} />
            </Specimen>
            <Specimen label="A node as a fact, and a wrap" note="A wrapped line starts clean.">
              <div className="max-w-64">
                <MetaList items={['Example Bank', <time key="t" dateTime="2026-12-02">Wed 2 Dec</time>, 'ends 0000', 'Ana']} />
              </div>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample id="facts" title="Facts" about="Label and value pairs: the details of one thing in a dialog, an opened row or a profile. A missing value reads Not set.">
          <Specimens columns={2}>
            <Specimen label="One column, labels on the left" stack>
              <Facts
                items={[
                  { label: 'Date', value: '2 December 2026' },
                  { label: 'Account', value: 'Example Bank, ends 0000' },
                  { label: 'Amount', value: <Money cents={-4312} /> },
                  { label: 'Category', value: undefined },
                ]}
              />
            </Specimen>
            <Specimen label="Two columns, labels above" stack>
              <Facts
                columns={2}
                items={[
                  { label: 'Owner', value: 'Ana' },
                  { label: 'Shared with', value: 'Ben' },
                  { label: 'Created', value: '1 Nov 2026' },
                  { label: 'Renews', value: 'Fri 4 Dec' },
                ]}
              />
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="rows"
          title="Rows and Row"
          about="A list with a hairline between rows and none after the last. A row does one of three things: it navigates, it opens something in place, or it carries its own controls. A clickable row holds text only."
        >
          <RowsSample />
        </Sample>

        <Sample
          id="data-table"
          title="DataTable"
          about="Records in columns. Numbers right-aligned and tabular, sort with an icon, a heading row per group, a row that opens something. Some columns show only from a width; on a phone each record is a Row. Switch the states above the table."
        >
          <DataTableSample />
        </Sample>

        <Sample id="table" title="Table" about="The parts for a table built by hand, in the same look. New lists of records use DataTable.">
          <Table>
            <caption className="sr-only">Heart-rate zones</caption>
            <THead>
              <TR>
                <TH>Zone</TH>
                <TH numeric>From</TH>
                <TH numeric>Time</TH>
              </TR>
            </THead>
            <TBody>
              <TR>
                <TD>Easy</TD>
                <TD numeric>118 bpm</TD>
                <TD numeric>24 min</TD>
              </TR>
              <TR>
                <TD>Steady</TD>
                <TD numeric>138 bpm</TD>
                <TD numeric>12 min</TD>
              </TR>
            </TBody>
          </Table>
        </Sample>

        <Sample
          id="badge"
          title="Badge"
          about="A 22px label, always a word. A badge that says a state takes state, and the kit picks the icon and the colour. A badge that is only a label takes a tone: neutral or accent."
        >
          <Specimens columns={2}>
            <Specimen label="Every state">
              <Badge state="ok">Done</Badge>
              <Badge state="warning">Close to the limit</Badge>
              <Badge state="error">Failed</Badge>
              <Badge state="waiting">Needs approval</Badge>
              <Badge state="info">New</Badge>
              <Badge state="unknown">No report</Badge>
              <Badge state="scheduled">Due Friday</Badge>
            </Specimen>
            <Specimen label="Labels: neutral, accent, with a plain icon">
              <Badge>Archived</Badge>
              <Badge tone="accent">Recommended</Badge>
              <Badge icon="user">Only you can do this</Badge>
            </Specimen>
            <Specimen label="Old tones" note="Only for code that has not moved yet. A label that wants green, amber or red is saying a state.">
              <Badge tone="in">Paid</Badge>
              <Badge tone="warn">Late</Badge>
              <Badge tone="out">Overdue</Badge>
            </Specimen>
            <Specimen label="Inside Calm">
              <Calm>
                <Badge state="error">Failed</Badge>
                <Badge tone="out">Overdue</Badge>
              </Calm>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="count"
          title="Count"
          about="A 20px pill with a number. Quiet for a plain total, accent when things wait for the person, out when things are down. A count that calls for the person always has a label."
        >
          <Specimens columns={4}>
            <Specimen label="Quiet: a plain total">
              <Count value={48} />
            </Specimen>
            <Specimen label="Accent: waiting for you">
              <Count value={3} label="3 waiting for you" tone="accent" />
            </Specimen>
            <Specimen label="Out: down or failed">
              <Count value={2} label="2 systems down" tone="out" />
            </Specimen>
            <Specimen label="Above 99" note="The label keeps the real number.">
              <Count value={128} label="128 to check" tone="accent" />
            </Specimen>
            <Specimen label="Inside Calm">
              <Calm>
                <Count value={2} label="2 failed" tone="out" />
              </Calm>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample id="status-dot" title="StatusDot" about="An 8px dot and its words. The dot is never alone.">
          <Specimens columns={3}>
            <Specimen label="Every tone" stack>
              <StatusDot tone="neutral">No state yet</StatusDot>
              <StatusDot tone="info">Syncing calendars</StatusDot>
              <StatusDot tone="in">Backups are running</StatusDot>
              <StatusDot tone="warn">Disk 81% full</StatusDot>
              <StatusDot tone="out">Home DNS resolver is down</StatusDot>
            </Specimen>
            <Specimen label="Inside Calm" stack>
              <Calm>
                <StatusDot tone="out">The plan could not be saved</StatusDot>
              </Calm>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="meter"
          title="Meter"
          about="How much of something is used: an 8px bar on a track, with its label and value text above it. Accent or neutral by default; good, warning and problem come with a word."
        >
          <Specimens columns={2}>
            <Specimen label="Accent, the default" stack>
              <Meter label="Plan" value={1284} max={2985} valueText="€1,284 of €2,985" note={`Day 2 of 31. ${hide('€415')} is free to spend.`} private />
            </Specimen>
            <Specimen label="Neutral, with a target tick" stack>
              <Meter label="Steps" tone="neutral" value={6200} max={12000} target={10000} valueText="6,200 of 10,000" />
            </Specimen>
            <Specimen label="Good, warning and problem, each with a word" stack>
              <Meter label="Savings" tone="in" value={62} max={100} valueText="62%" aside={<Badge state="ok">On track</Badge>} />
              <Meter label="Disk" tone="warn" value={81} max={100} valueText="81% full" aside={<Badge state="warning">High</Badge>} />
              <Meter label="Groceries" tone="out" value={460} max={400} valueText="€460 of €400" aside={<Badge state="error">Over</Badge>} private />
            </Specimen>
            <Specimen label="Thin, and under a Stat that already says it" stack>
              <Meter label="Protein" thin value={96} max={140} valueText="96 of 140 g" />
              <div>
                <Stat label="Spent in December" value={<Money cents={128400} whole />} size="sm" />
                <div className="mt-2">
                  <Meter label="Spent in December" labelHidden valueHidden value={1284} max={2985} valueText="€1,284 of €2,985" private />
                </div>
              </div>
            </Specimen>
            <Specimen label="Inside Calm" stack>
              <Calm>
                <Meter label="Sessions" tone="out" value={2} max={4} valueText="2 of 4" aside={<Badge state="error">Behind</Badge>} />
              </Calm>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample
          id="disclosure"
          title="Disclosure"
          about="A row with a chevron that turns and opens in place, for things most people skip. Closed content is not in the page. It keeps its own state, or opens from code."
        >
          <DisclosureSample />
        </Sample>

        <Sample id="code-and-kbd" title="Code and Kbd" about="The Hub's only monospace. Code is a command, a file name or an id the person may type. Kbd is a shortcut hint, not drawn on touch.">
          <Specimens columns={2}>
            <Specimen label="Code in a sentence">
              <p className="text-body text-fg">
                Run <Code>homehub migrate</Code> to update the database.
              </p>
            </Specimen>
            <Specimen label="Keys" note="Not drawn on touch, where there is no keyboard. A hint around the keys goes with them, words and all.">
              {/* The words around the keys hide on touch too, or "move, hides amounts" is left behind. */}
              <span className="inline-flex items-center gap-1.5 text-meta text-fg-2 touch:hidden">
                <Kbd>J</Kbd>
                <Kbd>K</Kbd> move,
                <Kbd>Shift</Kbd>
                <Kbd>P</Kbd> hides amounts
              </span>
            </Specimen>
          </Specimens>
        </Sample>

        <Sample id="copy-field" title="CopyField" about="A read-only value the person copies, with a Copy button that answers with the toast Copied. A long value scrolls inside the box, or shows in full with multiline.">
          <Specimens columns={2}>
            <Specimen label="One line" stack>
              <CopyField label="Redirect address" value="https://hub.example/auth/google/callback" hint="Paste it in the Google console." />
            </Specimen>
            <Specimen label="Multiline, shown in full" stack>
              <CopyField label="Recovery phrase" value="harbour-lantern-violet-orchard-pebble-summit-meadow-cobalt" multiline />
            </Specimen>
          </Specimens>
        </Sample>
      </Sheet>
    </Family>
  )
}

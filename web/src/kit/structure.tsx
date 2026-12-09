import {
  ActionBar,
  Badge,
  Button,
  Card,
  CardTitle,
  Cell,
  Chip,
  ChipGroup,
  Dialog,
  DialogContent,
  Facts,
  IconButton,
  Meter,
  Money,
  NumberField,
  OptionGroup,
  Option,
  PageHeader,
  Row,
  Rows,
  Scale,
  SectionHeader,
  Segmented,
  Sheet,
  SheetGrid,
  SheetSection,
  Split,
  SplitItem,
  Stat,
  StepFlow,
  TabNav,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
  TextLink,
  Textarea,
  Toolbar,
  ToolbarSpacer,
  toast,
  useIsDesktop,
  usePrivateText,
  type TabNavItem,
} from '@homehub/sdk'
import * as React from 'react'
import { Family, PageSample, Preview, Specimen, Specimens } from './gallery'

/*
 * Page structure: the page header, tabs, the sheet with its sections, grid and
 * toolbar, the split view, the step flow and the bar of actions. These live on the page itself, so
 * their samples sit on the page background; a sheet never sits on a sheet.
 */

/* ---------- Page header ---------- */

function HeaderPreviews() {
  return (
    <div className="flex flex-col gap-8">
      <Specimen label="With a back link and a quiet badge: a page one level down" stack>
        <Preview>
          <PageHeader title="Holdings" back={{ to: '/kit', label: 'Trading' }} badge={<Badge>Archived</Badge>} />
        </Preview>
      </Specimen>
      <Specimen
        label="With a subtitle, a switcher and actions"
        note="A Segmented stands in for SpaceSwitcher here, which shows only in a module with shared spaces. One primary button at most; the eye button goes last."
        stack
      >
        <Preview>
          <PageHeader
            title="Budget"
            subtitle="Wednesday 2 December"
            switcher={
              <Segmented
                label="Space"
                value="private"
                onValueChange={() => undefined}
                options={[
                  { value: 'private', label: 'Private' },
                  { value: 'home', label: 'Home' },
                ]}
              />
            }
            actions={
              <>
                <Button variant="secondary" icon="upload">
                  Import statement
                </Button>
                <IconButton icon="eye" label="Present mode (hide amounts)" tooltip={false} />
              </>
            }
          />
        </Preview>
      </Specimen>
    </div>
  )
}

/* ---------- Tabs ---------- */

const TABS: { key: string; label: string; extra?: Partial<TabNavItem> }[] = [
  { key: 'overview', label: 'Overview' },
  { key: 'payments', label: 'Payments', extra: { count: 9, countLabel: '9 need a category', countTone: 'accent' } },
  { key: 'plan', label: 'Plan' },
  { key: 'goals', label: 'Goals', extra: { mark: { state: 'warning', label: 'Off target' } } },
  { key: 'subscriptions', label: 'Subscriptions', extra: { count: 14 } },
  { key: 'settings', label: 'Settings' },
]

/**
 * TabNav is made of router links. Here a press only moves the current tab (the gallery has one address),
 * so the current tab points at this page and the others at addresses that are never opened.
 */
function TabNavSample() {
  const [current, setCurrent] = React.useState('overview')
  const items: TabNavItem[] = TABS.map((tab) => ({
    to: tab.key === current ? '/kit' : `/kit/${tab.key}`,
    end: true,
    label: tab.label,
    'data-tab': tab.key,
    ...tab.extra,
  }))
  return (
    <div
      onClickCapture={(event) => {
        const link = (event.target as HTMLElement).closest<HTMLElement>('[data-tab]')
        if (!link) return
        event.preventDefault()
        setCurrent(link.dataset.tab ?? 'overview')
      }}
    >
      <TabNav label="Budget" items={items} />
    </div>
  )
}

function TabsSample() {
  return (
    <Tabs defaultValue="week">
      <TabsList aria-label="Meals">
        <TabsTrigger value="week">This week</TabsTrigger>
        <TabsTrigger value="shopping" count={3} countLabel="3 to buy" countTone="accent">
          Shopping list
        </TabsTrigger>
        <TabsTrigger value="recipes" count={42}>
          Recipes
        </TabsTrigger>
        <TabsTrigger value="old" disabled>
          Archive
        </TabsTrigger>
      </TabsList>
      <TabsContent value="week">
        <p className="text-body text-fg-2">Seven dinners planned, two of them by Ana.</p>
      </TabsContent>
      <TabsContent value="shopping">
        <p className="text-body text-fg-2">Milk, rye bread and apples are still to buy.</p>
      </TabsContent>
      <TabsContent value="recipes">
        <p className="text-body text-fg-2">42 recipes, the newest is beetroot soup.</p>
      </TabsContent>
    </Tabs>
  )
}

/* ---------- Sheet ---------- */

function SheetSample() {
  const [period, setPeriod] = React.useState('month')
  const [view, setView] = React.useState('list')
  const [open, setOpen] = React.useState(true)
  const hide = usePrivateText()
  return (
    <Sheet>
      <Toolbar sticky>
        <Segmented
          label="Period"
          value={period}
          onValueChange={setPeriod}
          options={[
            { value: 'month', label: 'Month' },
            { value: 'year', label: 'Year' },
          ]}
        />
        <ChipGroup label="Show">
          <Chip pressed={open} onPressedChange={setOpen} count={9}>
            Needs a category
          </Chip>
        </ChipGroup>
        <span className="text-meta text-fg-3">48 payments</span>
        <ToolbarSpacer />
        <Segmented
          label="View"
          value={view}
          onValueChange={setView}
          options={[
            { value: 'list', label: 'List' },
            { value: 'chart', label: 'Chart' },
          ]}
        />
      </Toolbar>
      <SheetGrid columns="5-7">
        <Cell title="Spent in December">
          <Stat label="Spent" labelHidden value={<Money cents={128400} whole />} note={`${hide('€212')} less than at this point in November`} />
        </Cell>
        <Cell title="Plan" aside="Day 2 of 31">
          <Meter label="Plan" labelHidden value={1284} max={2985} valueText="€1,284 of €2,985" private note={`${hide('€415')} is free to spend after must-pay and targets.`} />
        </Cell>
      </SheetGrid>
      <SheetGrid columns={4} phoneColumns={2}>
        <Cell>
          <Stat size="sm" label="Income" value={<Money cents={340000} whole />} />
        </Cell>
        <Cell>
          <Stat size="sm" label="Net" tone="in" value={<Money cents={211600} whole sign="always" />} />
        </Cell>
        <Cell>
          <Stat size="sm" label="Invested" value={<Money cents={28100} whole />} />
        </Cell>
        <Cell>
          <Stat size="sm" label="Savings rate" value="62%" />
        </Cell>
      </SheetGrid>
      <SheetSection title="Where it went" aside="13 categories" action={<TextLink href="#rows" standalone>Show all</TextLink>}>
        <Rows>
          <Row title="Groceries" description="31 payments" value={<Money cents={41200} whole />} />
          <Row title="Home" description="Rent and electricity" value={<Money cents={38000} whole />} />
          <Row title="Transport" description="Fuel and the bus pass" value={<Money cents={14600} whole />} />
        </Rows>
      </SheetSection>
      <SheetGrid columns={3}>
        <Cell title="Ana">
          <p className="text-body text-fg-2">Cells in a row share one height.</p>
        </Cell>
        <Cell title="Ben">
          <p className="text-body text-fg-2">An empty last cell stays plain.</p>
        </Cell>
        <Cell />
      </SheetGrid>
      <SheetSection title="A narrow section" width="narrow">
        <p className="text-body text-fg-2">
          With width narrow a section keeps its running text to 42rem inside a wide page, about 75 characters a line, so a paragraph stays easy to read even when the
          sheet is as wide as the window.
        </p>
      </SheetSection>
    </Sheet>
  )
}

/* ---------- Split ---------- */

const SPLIT_ITEMS = [
  {
    id: 'split-trip',
    title: 'Budget for the Lisbon trip',
    description: 'Ana asked how much to set aside for the weekend in Lisbon.',
    meta: ['Budget', '2 hours ago'],
    badge: <Badge state="waiting">Needs your answer</Badge>,
    facts: [
      { label: 'Asked by', value: 'Ana' },
      { label: 'Asked', value: 'Wed 2 Dec, 10:40' },
      { label: 'Holds back', value: '21% of the plan' },
    ],
  },
  {
    id: 'split-dns',
    title: 'Home DNS resolver is down',
    description: 'The resolver stopped answering at 06:10.',
    meta: ['Status', '06:10'],
    badge: <Badge state="error">Down</Badge>,
    facts: [
      { label: 'Since', value: 'Wed 2 Dec, 06:10' },
      { label: 'Checked', value: '12 times' },
    ],
  },
  {
    id: 'split-plan',
    title: 'Gym plan for December',
    description: 'Ben shared a new plan with four days a week.',
    meta: ['Fitness', 'yesterday'],
    badge: null,
    facts: [
      { label: 'Shared by', value: 'Ben' },
      { label: 'Days a week', value: '4' },
      { label: 'Starts', value: undefined },
    ],
  },
]

function SplitSample() {
  const desktop = useIsDesktop()
  const [picked, setPicked] = React.useState<string | null>(null)
  // Side by side the first item is open; one pane at a time the list comes first.
  const selected = picked ?? (desktop ? 'split-trip' : null)
  const item = SPLIT_ITEMS.find((entry) => entry.id === selected)
  return (
    <Sheet>
      <Split
        selected={selected}
        onBack={() => setPicked(null)}
        backLabel="All 3"
        list={SPLIT_ITEMS.map((entry) => (
          <SplitItem
            key={entry.id}
            id={entry.id}
            title={entry.title}
            description={entry.description}
            meta={entry.meta}
            badge={entry.badge}
            onClick={() => setPicked(entry.id)}
          />
        ))}
        detail={
          item ? (
            <div className="p-(--card-pad)">
              <h4 className="text-heading text-fg">{item.title}</h4>
              <p className="mt-1 max-w-2xl text-body text-fg-2">{item.description}</p>
              <Facts className="mt-5" items={item.facts} />
              <div className="mt-6 flex flex-wrap gap-2">
                <Button variant="secondary" onClick={() => toast({ title: 'Snoozed for 1 day' })}>
                  Snooze 1 day
                </Button>
              </div>
            </div>
          ) : (
            <p className="p-(--card-pad) text-body text-fg-2">Pick an item to see it here.</p>
          )
        }
      />
    </Sheet>
  )
}

/* ---------- Step flow ---------- */

function FlowSample() {
  const [open, setOpen] = React.useState(false)
  const [step, setStep] = React.useState(1)
  const [mood, setMood] = React.useState<string | null>(null)
  const [energy, setEnergy] = React.useState<number | null>(null)
  const [note, setNote] = React.useState('')
  const [error, setError] = React.useState<string | undefined>()
  const [saving, setSaving] = React.useState(false)

  const reset = (next: boolean) => {
    setOpen(next)
    if (next) return
    setStep(1)
    setMood(null)
    setEnergy(null)
    setNote('')
    setError(undefined)
    setSaving(false)
  }
  const next = () => {
    if (step === 1 && !mood) return setError('Pick one to go on')
    if (step === 2 && energy === null) return setError('Pick a number to go on')
    setError(undefined)
    if (step < 3) return setStep(step + 1)
    setSaving(true)
    setTimeout(() => {
      reset(false)
      toast({ title: 'Morning saved' })
    }, 900)
  }
  const titles = ['How did you sleep?', 'How much energy do you have?', 'Anything on your mind?']
  return (
    <>
      <div className="flex flex-wrap items-center gap-3">
        <Button variant="secondary" onClick={() => reset(true)}>
          Open the sample flow
        </Button>
        <span className="text-meta text-fg-3">Three steps; try Next without an answer.</span>
      </div>
      <Dialog open={open} onOpenChange={reset}>
        <DialogContent title="Sample flow" description="A flow takes the whole page. Here it opens in a dialog, so the gallery stays one page." size="lg">
          <StepFlow
            label="Morning"
            step={step}
            of={3}
            title={titles[step - 1]}
            onBack={step > 1 ? () => setStep(step - 1) : undefined}
            onSkip={step === 3 ? next : undefined}
            onNext={next}
            nextLabel={step === 3 ? 'Start the day' : 'Next'}
            nextLoading={saving}
            error={error}
            errorField={step === 1 ? 'flow-mood' : step === 2 ? 'flow-energy' : undefined}
          >
            {step === 1 ? (
              <OptionGroup id="flow-mood" label="How did you sleep?" value={mood} onValueChange={setMood}>
                <Option value="well" title="Well" description="Seven hours or more" />
                <Option value="short" title="Short" description="Under six hours" />
                <Option value="broken" title="Broken" description="Woke up more than twice" />
              </OptionGroup>
            ) : step === 2 ? (
              <Scale id="flow-energy" label="Energy" labelHidden min={1} max={5} lowLabel="Low" highLabel="High" value={energy} onValueChange={setEnergy} />
            ) : (
              <Textarea aria-label="Anything on your mind?" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional" />
            )}
          </StepFlow>
        </DialogContent>
      </Dialog>
    </>
  )
}

/* ---------- Action bar ---------- */

function ActionBarSample() {
  const [weight, setWeight] = React.useState<number | null>(60)
  const [reps, setReps] = React.useState<number | null>(8)
  return (
    <Sheet>
      <SheetSection title="Squat" aside="Set 3 of 5">
        <div className="grid max-w-2xl gap-5 sm:grid-cols-2">
          <NumberField label="Weight" value={weight} onValueChange={setWeight} step={2.5} min={0} unit="kg" />
          <NumberField label="Reps" value={reps} onValueChange={setReps} min={0} />
        </div>
      </SheetSection>
      <ActionBar
        above={
          <>
            <span className="text-body font-medium text-fg tabular-nums">Rest 1:30</span>
            <Button variant="ghost" size="sm" onClick={() => toast({ title: 'Rest skipped' })}>
              Skip rest
            </Button>
            <Button variant="secondary" size="sm" onClick={() => toast({ title: '30 seconds added' })}>
              30 s more
            </Button>
          </>
        }
        start={<Button variant="secondary">Back</Button>}
      >
        <Button variant="primary" onClick={() => toast({ title: 'Set logged' })}>
          Log set
        </Button>
      </ActionBar>
    </Sheet>
  )
}

/* ---------- Segmented ---------- */

function SegmentedSample() {
  const [period, setPeriod] = React.useState('month')
  const [list, setList] = React.useState('check')
  const [view, setView] = React.useState('list')
  return (
    <Specimens columns={3}>
      <Specimen label="Two views" note="Arrow keys move and pick.">
        <Segmented
          label="Period"
          value={period}
          onValueChange={setPeriod}
          options={[
            { value: 'month', label: 'Month' },
            { value: 'year', label: 'Year' },
          ]}
        />
      </Specimen>
      <Specimen label="With counts">
        <Segmented
          label="Payments"
          value={list}
          onValueChange={setList}
          options={[
            { value: 'check', label: 'Needs a category', count: 9, countLabel: '9 to check' },
            { value: 'all', label: 'All', count: 48 },
          ]}
        />
      </Specimen>
      <Specimen label="One view not ready" note="A disabled view is skipped by the keys.">
        <Segmented
          label="View"
          value={view}
          onValueChange={setView}
          options={[
            { value: 'list', label: 'List' },
            { value: 'board', label: 'Board' },
            { value: 'map', label: 'Map', disabled: true },
          ]}
        />
      </Specimen>
    </Specimens>
  )
}

export function StructureFamily() {
  return (
    <Family id="page-structure" aside="Every page is a header, optional tabs, then one sheet">
      <PageSample
        id="page-header"
        title="Page and page header"
        about="Each screen renders its own Page: the one h1, a subtitle, a back link one level down, a switcher, a quiet badge and at most one primary and two other actions. The live one is at the top of this page; while Present mode is on it shows the Present mode badge by itself."
      >
        <HeaderPreviews />
      </PageSample>

      <PageSample
        id="tabs"
        title="Tabs"
        about="TabNav for the pages of a module (links, aria-current), Tabs for panels in place. Same look: text tabs on a hairline, a 2px bar under the current one. A count says how many; an accent count needs the person; a mark says a state. On a phone the row scrolls sideways."
      >
        <TabNavSample />
        <Sheet>
          <SheetSection title="Tabs in place">
            <TabsSample />
            <p className="mt-4 text-meta text-fg-3">Archive is switched off: it cannot be picked and the arrow keys skip it.</p>
          </SheetSection>
        </Sheet>
      </PageSample>

      <PageSample
        id="sheet"
        title="Sheet, toolbar, grid and cells"
        about="A page's content sits on one sheet, cut into sections and cells by hairlines. A toolbar is the sheet's first row and scopes everything in it; with sticky it stays in view. A ruled grid splits a section into cells, one column on a phone or two with phoneColumns."
      >
        <SheetSample />
      </PageSample>

      <PageSample
        id="section"
        title="Section header"
        about="Replaces the capital-letter label above a group. A heading, an optional quiet aside on its baseline and one link or small button on the right. Use a Section when a page has truly separate parts, each with its own sheet."
      >
        <SectionHeader title="Working now" aside="4 agents, none of them needs you" action={<TextLink href="#split" standalone>Show all</TextLink>} level={4} />
        <Sheet>
          <SheetSection>
            <Rows>
              <Row title="Budget import" description="Reading the December statement" value="2 min" />
              <Row title="Gift ideas for Ana" description="Looking at three shops" value="5 min" />
            </Rows>
          </SheetSection>
        </Sheet>
      </PageSample>

      <PageSample id="segmented" title="Segmented" about="A switch between two to four views of the same data. An answer in a form is a RadioGroup or a single ChipGroup instead.">
        <Sheet>
          <SheetSection>
            <SegmentedSample />
          </SheetSection>
        </Sheet>
      </PageSample>

      <PageSample
        id="split"
        title="Split"
        about="A list and the detail of the item picked from it, side by side from 1024. Under that it is one pane at a time, with a Back link. J and K move while focus is in the split."
      >
        <SplitSample />
      </PageSample>

      <PageSample
        id="step-flow"
        title="Step flow"
        about="A full page of steps, one question each. Next is never disabled: a missing answer shows what is missing in the warning colours and moves focus to the field."
      >
        <FlowSample />
      </PageSample>

      <PageSample
        id="action-bar"
        title="Action bar"
        about="The one row of actions that stays in view at the bottom of a flow, a long form or a running session. At most one primary, on the right. Above it may sit a live readout with its own small controls."
      >
        <ActionBarSample />
      </PageSample>

      <PageSample id="card" title="Card" about="One separate thing on the page background, such as the sign-in box. Never on a sheet.">
        <div className="max-w-sm">
          <Card>
            <CardTitle as="h3">Ana invited you</CardTitle>
            <p className="mt-1 text-body text-fg-2">Join the Home space to share the budget and the shopping list.</p>
            <div className="mt-4">
              <Button variant="primary" block>
                Join Home
              </Button>
            </div>
          </Card>
        </div>
      </PageSample>
    </Family>
  )
}

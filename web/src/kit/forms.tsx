import {
  Button,
  Calm,
  Checkbox,
  Chip,
  ChipGroup,
  DateField,
  Field,
  FileField,
  Input,
  Money,
  NumberField,
  Option,
  OptionGroup,
  PasswordField,
  PeriodBar,
  PeriodContext,
  RadioGroup,
  Scale,
  SearchField,
  Select,
  Sheet,
  Switch,
  Textarea,
  TimeField,
  periodLabel,
  toast,
  type Period,
  type PeriodRules,
  type PeriodState,
} from '@homehub/sdk'
import * as React from 'react'
import { Family, Sample, Specimen, Specimens } from './gallery'

/*
 * Forms. Every control here is controlled and holds what you type; nothing is sent.
 * A control's name is its label: `Field label` names the Input, Textarea or Select inside it, the
 * self-labelled fields take `label` themselves.
 */

/** The focus look, drawn still: a picture cannot hold real keyboard focus. */
const FOCUS_AS_DRAWN = 'border-accent outline-2 outline-offset-2 outline-ring'

const CATEGORIES = [
  { value: 'groceries', label: 'Groceries' },
  { value: 'home', label: 'Home' },
  { value: 'transport', label: 'Transport' },
  { value: 'kids', label: 'Kids' },
  { value: 'gifts', label: 'Gifts', disabled: true },
]

function FieldSample() {
  const [name, setName] = React.useState('Lisbon weekend')
  const [budget, setBudget] = React.useState('')
  const [iban, setIban] = React.useState('XX00 0000')
  const [note, setNote] = React.useState('')
  return (
    <Specimens columns={3}>
      <Specimen label="Label and value" stack>
        <Field label="Trip name">
          <Input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
      </Specimen>
      <Specimen label="With a hint and a placeholder" stack>
        <Field label="Monthly budget" hint="Leave empty for no limit">
          <Input inputMode="decimal" placeholder="1250.00" value={budget} onChange={(e) => setBudget(e.target.value)} />
        </Field>
      </Specimen>
      <Specimen label="Optional" note="Written beside the label; required has no mark." stack>
        <Field label="Note for Ana" optional>
          <Input value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </Specimen>
      <Specimen label="With an error" note="Says what is wrong and what to do. Read out when it appears." stack>
        <Field label="Account number" error="Enter the whole IBAN, for example XX00 0000 0000 0000 0000">
          <Input value={iban} onChange={(e) => setIban(e.target.value)} />
        </Field>
      </Specimen>
      <Specimen label="Error inside Calm" stack>
        <Calm>
          <Field label="Bedtime" error="Pick a time to go on">
            <Input value="" onChange={() => undefined} />
          </Field>
        </Calm>
      </Specimen>
      <Specimen label="Disabled" stack>
        <Field label="Currency" hint="Set by the account">
          <Input value="EUR" disabled onChange={() => undefined} />
        </Field>
      </Specimen>
      <Specimen label="Focus, drawn as it looks" note="Tab into any field to see the real one." stack>
        <Field label="Payee">
          <Input value="Corner Shop" className={FOCUS_AS_DRAWN} onChange={() => undefined} />
        </Field>
      </Specimen>
      <Specimen label="Label hidden" note="Only where a table header or row title already shows the same words." stack>
        <Field label="Amount for Corner Shop" labelHidden>
          <Input inputMode="decimal" value="43.12" onChange={() => undefined} />
        </Field>
      </Specimen>
    </Specimens>
  )
}

function TextareaSample() {
  const [text, setText] = React.useState('Bring the tent back from Ben before Friday.')
  const [empty, setEmpty] = React.useState('')
  return (
    <Specimens columns={2}>
      <Specimen label="Textarea" note="It grows by hand from its corner, never by itself." stack>
        <Field label="Note">
          <Textarea value={text} onChange={(e) => setText(e.target.value)} />
        </Field>
      </Specimen>
      <Specimen label="With an error" stack>
        <Field label="Why" error="Write a few words, so Ana knows what it is for">
          <Textarea value={empty} onChange={(e) => setEmpty(e.target.value)} />
        </Field>
      </Specimen>
    </Specimens>
  )
}

function SelectSample() {
  const [category, setCategory] = React.useState('')
  const [chosen, setChosen] = React.useState('home')
  return (
    <Specimens columns={2}>
      <Specimen label="Nothing chosen yet" note="Open it: one option is not available right now." stack>
        <Field label="Category">
          <Select options={CATEGORIES} value={category} onValueChange={setCategory} placeholder="Pick a category" />
        </Field>
      </Specimen>
      <Specimen label="With a value, and disabled" stack>
        <Field label="Category">
          <Select options={CATEGORIES} value={chosen} onValueChange={setChosen} />
        </Field>
        <Field label="Account" hint="Only one account is linked">
          <Select options={[{ value: 'example', label: 'Example Bank, ends 0000' }]} value="example" disabled />
        </Field>
      </Specimen>
    </Specimens>
  )
}

function CheckboxSample() {
  const [milk, setMilk] = React.useState(true)
  const [bread, setBread] = React.useState(false)
  const items = [milk, bread]
  const some = items.some(Boolean) && !items.every(Boolean)
  return (
    <Specimens columns={2}>
      <Specimen label="Off, on, some of a group, and disabled" note="The words are part of the target." stack>
        <Checkbox
          label="Everything on the list"
          checked={items.every(Boolean)}
          indeterminate={some}
          onChange={(e) => {
            setMilk(e.target.checked)
            setBread(e.target.checked)
          }}
        />
        <Checkbox label="Milk" description="2 litres" checked={milk} onChange={(e) => setMilk(e.target.checked)} />
        <Checkbox label="Rye bread" checked={bread} onChange={(e) => setBread(e.target.checked)} />
        <Checkbox label="Coffee beans" description="Out of stock at Corner Shop" disabled checked={false} onChange={() => undefined} />
      </Specimen>
    </Specimens>
  )
}

function SwitchSample() {
  const [summary, setSummary] = React.useState(true)
  const [alerts, setAlerts] = React.useState(false)
  return (
    <Specimens columns={2}>
      <Specimen label="On, off, and disabled" note="The thumb's side says on or off, so it is not colour alone." stack>
        <Switch label="Weekly summary" description="Sent on Monday morning" checked={summary} onChange={(e) => setSummary(e.target.checked)} />
        <Switch label="Alerts at night" checked={alerts} onChange={(e) => setAlerts(e.target.checked)} />
        <Switch label="Shift+P hides amounts" description="Turned off by the owner" checked disabled onChange={() => undefined} />
      </Specimen>
    </Specimens>
  )
}

function RadioSample() {
  const [plan, setPlan] = React.useState<string | null>('monthly')
  const [split, setSplit] = React.useState<string | null>(null)
  return (
    <Specimens columns={2}>
      <Specimen label="In a Field, with descriptions and one disabled" note="Arrow keys move and pick." stack>
        <Field label="How often" hint="You can change it later">
          <RadioGroup
            value={plan}
            onValueChange={setPlan}
            options={[
              { value: 'weekly', label: 'Every week' },
              { value: 'monthly', label: 'Every month', description: 'On the 1st' },
              { value: 'yearly', label: 'Every year', description: 'Only for paid plans', disabled: true },
            ]}
          />
        </Field>
      </Specimen>
      <Specimen label="With an error" stack>
        <Field label="Who pays" error="Pick who pays to go on">
          <RadioGroup
            value={split}
            onValueChange={setSplit}
            options={[
              { value: 'ana', label: 'Ana' },
              { value: 'ben', label: 'Ben' },
              { value: 'half', label: 'Half each' },
            ]}
          />
        </Field>
      </Specimen>
    </Specimens>
  )
}

function OptionSample() {
  const [answer, setAnswer] = React.useState<string | null>('a')
  return (
    <Specimens columns={1}>
      <Specimen label="Chosen, recommended, with prices, and one that cannot be picked" note="Keys 1 to 9 pick while focus is in the group; Enter on the chosen one sends it." stack>
        <div className="max-w-2xl">
          <OptionGroup label="Your answer" value={answer} onValueChange={setAnswer} onSubmit={() => toast({ title: 'Answer sent' })}>
            <Option value="a" title="The train and two nights" description="The weekend as planned" price={<Money cents={30000} whole />} />
            <Option value="b" title="Add the museum pass" description="And two dinners out" price={<Money cents={45000} whole />} recommended />
            <Option value="c" title="Wait for the January budget" description="Not ready to decide" />
            <Option value="d" title="Use the gift money" description="Nothing left on that account" disabled />
          </OptionGroup>
        </div>
      </Specimen>
    </Specimens>
  )
}

function SearchSample() {
  const [query, setQuery] = React.useState('Ana')
  const [other, setOther] = React.useState('')
  return (
    <Specimens columns={2}>
      <Specimen label="With text" note="The clear button shows while there is text; its touch area is 44px." stack>
        <SearchField label="Search payments" placeholder="Search payments" value={query} onValueChange={setQuery} />
      </Specimen>
      <Specimen label="Empty" stack>
        <SearchField label="Search recipes" placeholder="Search recipes" value={other} onValueChange={setOther} />
      </Specimen>
    </Specimens>
  )
}

function ChipSample() {
  const [blocked, setBlocked] = React.useState(true)
  const [mine, setMine] = React.useState(false)
  const [size, setSize] = React.useState<string | null>('m')
  const [filters, setFilters] = React.useState(['Groceries', 'Card, ends 1111'])
  return (
    <Specimens columns={2}>
      <Specimen label="Filter chips" note="On and off, a count, and a count of 0 that is disabled and says why.">
        <ChipGroup label="Show">
          <Chip pressed={blocked} onPressedChange={setBlocked} count={3}>
            Blocked
          </Chip>
          <Chip pressed={mine} onPressedChange={setMine} icon="user">
            Mine
          </Chip>
          <Chip count={0}>Held back</Chip>
        </ChipGroup>
      </Specimen>
      <Specimen label="One choice: a radiogroup of chips" note="Arrow keys move. A second tap on the chosen chip clears it.">
        <ChipGroup label="Portion" type="single" value={size} onValueChange={setSize} clearable>
          <Chip value="s">Small</Chip>
          <Chip value="m">Medium</Chip>
          <Chip value="l">Large</Chip>
          <Chip value="xl" reason="Not for this recipe" disabled>
            Family size
          </Chip>
        </ChipGroup>
      </Specimen>
      <Specimen label="Filters already applied" note="The chip is a label with one remove button.">
        {filters.length > 0 ? (
          <ChipGroup label="Filters">
            {filters.map((filter) => (
              <Chip key={filter} onRemove={() => setFilters(filters.filter((f) => f !== filter))}>
                {filter}
              </Chip>
            ))}
          </ChipGroup>
        ) : (
          <Button variant="ghost" size="sm" onClick={() => setFilters(['Groceries', 'Card, ends 1111'])}>
            Put the filters back
          </Button>
        )}
      </Specimen>
      <Specimen label="A disabled group">
        <ChipGroup label="Days" disabled>
          <Chip pressed>Mon</Chip>
          <Chip>Wed</Chip>
          <Chip pressed>Fri</Chip>
        </ChipGroup>
      </Specimen>
    </Specimens>
  )
}

function NumberSample() {
  const [weight, setWeight] = React.useState<number | null>(75.8)
  const [hours, setHours] = React.useState<number | null>(null)
  const [sets, setSets] = React.useState<number | null>(3)
  const [days, setDays] = React.useState<number | null>(9)
  return (
    <Specimens columns={2}>
      <Specimen label="With a unit, steps of 0.1" note="Type 76,0 with a comma, or hold a button to repeat." stack>
        <NumberField label="Weight" value={weight} onValueChange={setWeight} step={0.1} min={30} max={300} unit="kg" />
      </Specimen>
      <Specimen label="No answer yet" note="The first plus starts from 7 and gives 7.5." stack>
        <NumberField label="Sleep" value={hours} onValueChange={setHours} step={0.5} startAt={7} min={0} max={14} unit="h" placeholder="Not set" />
      </Specimen>
      <Specimen label="Large, for the gym" note="48px buttons everywhere." stack>
        <NumberField label="Sets" value={sets} onValueChange={setSets} min={1} max={10} size="lg" decreaseLabel="One set less" increaseLabel="One set more" />
      </Specimen>
      <Specimen label="With an error" stack>
        <NumberField label="Days a week" value={days} onValueChange={setDays} min={1} max={7} error="Pick 1 to 7 days" />
      </Specimen>
    </Specimens>
  )
}

function ScaleSample() {
  const [energy, setEnergy] = React.useState<number | null>(3)
  const [effort, setEffort] = React.useState<number | null>(7)
  const [mood, setMood] = React.useState<number | null>(null)
  return (
    <Specimens columns={2}>
      <Specimen label="Five boxes with end words" note="A second tap on the chosen box clears it." stack>
        <Scale label="Energy" min={1} max={5} lowLabel="Low" highLabel="High" value={energy} onValueChange={setEnergy} clearable />
      </Specimen>
      <Specimen label="A word for every answer" stack>
        <Scale label="Mood" min={1} max={5} labels={['Rough', 'Poor', 'OK', 'Good', 'Great']} value={mood} onValueChange={setMood} hint="How was the day" />
      </Specimen>
      <Specimen label="Ten boxes, words for some" note="Two rows of five on a phone, so each stays 44 wide." stack>
        <Scale label="Effort" min={1} max={10} labels={{ 1: 'Very easy', 7: 'Very hard', 10: 'All out' }} value={effort} onValueChange={setEffort} />
      </Specimen>
      <Specimen label="With an error, and disabled" stack>
        <Scale label="Pain" min={1} max={5} lowLabel="None" highLabel="Strong" value={null} onValueChange={() => undefined} error="Pick a number to go on" />
        <Scale label="Sleep quality" min={1} max={5} value={4} onValueChange={() => undefined} disabled hint="Filled in by the watch" />
      </Specimen>
    </Specimens>
  )
}

function DateSample() {
  const [day, setDay] = React.useState<string | null>('2026-12-02')
  const [due, setDue] = React.useState<string | null>('')
  return (
    <Specimens columns={2}>
      <Specimen label="With a day and a hint" note="The field writes the day in words under itself." stack>
        <DateField label="Date" value={day} onValueChange={setDay} hint="The day of the payment" />
      </Specimen>
      <Specimen label="Optional and empty" stack>
        <DateField label="Due" value={due} onValueChange={setDue} optional />
      </Specimen>
    </Specimens>
  )
}

function TimeSample() {
  const [time, setTime] = React.useState<string | null>('07:30')
  const [late, setLate] = React.useState<string | null>('')
  return (
    <Specimens columns={2}>
      <Specimen label="With a time" stack>
        <TimeField label="Wake up" value={time} onValueChange={setTime} />
      </Specimen>
      <Specimen label="With an error" stack>
        <TimeField label="Bedtime" value={late} onValueChange={setLate} error="Pick a time to go on" />
      </Specimen>
    </Specimens>
  )
}

// Made-up files of a fixed size, so the picked and uploading states can be drawn without a pick.
const PICKED = new File(['x'.repeat(48_640)], 'statement-december.csv', { type: 'text/csv' })
const UPLOADING = new File(['x'.repeat(212_000)], 'receipt-shop.jpg', { type: 'image/jpeg' })

function FileSample() {
  const [picked, setPicked] = React.useState<readonly File[]>([PICKED])
  return (
    <Specimens columns={2}>
      <Specimen label="Ready for a file" note="Drop a file on it or choose one. It only picks: sending is always a separate button." stack>
        <FileField
          label="Statement"
          accept=".csv,.xml"
          hint="CSV or XML from your bank, up to 5 MB"
          onFiles={(files) => toast({ title: `${files[0]?.name ?? 'A file'} picked`, description: 'Nothing was sent: this is the gallery.' })}
        />
      </Specimen>
      <Specimen label="Several files, with an error" stack>
        <FileField label="Receipts" accept="image/*" multiple error="Pick at least one photo of the receipt" onFiles={() => undefined} />
      </Specimen>
      <Specimen label="A file picked" note="Its name and size, and Remove. Choose another to swap it." stack>
        <FileField label="Last statement" accept=".csv,.xml" files={picked} onFiles={setPicked} onRemove={() => setPicked([])} />
      </Specimen>
      <Specimen label="While it uploads, and disabled" note="Busy is only for an editor that saves every change at once." stack>
        <FileField label="Photo" accept="image/*" busy files={[UPLOADING]} onFiles={() => undefined} />
        <FileField label="Contract" accept=".pdf" disabled hint="Ask Ana to turn on uploads" onFiles={() => undefined} />
      </Specimen>
    </Specimens>
  )
}

function PasswordSample() {
  const [current, setCurrent] = React.useState('correct horse')
  const [fresh, setFresh] = React.useState('short')
  return (
    <Specimens columns={2}>
      <Specimen label="Signing in" note="Show turns the box into text until the form is sent. Its touch area is 44px." stack>
        <PasswordField label="Password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
      </Specimen>
      <Specimen label="Choosing one, with a hint and an error" stack>
        <PasswordField
          label="New password"
          autoComplete="new-password"
          hint="At least 12 characters"
          error={fresh.length < 12 ? 'Use at least 12 characters' : undefined}
          value={fresh}
          onChange={(e) => setFresh(e.target.value)}
        />
      </Specimen>
    </Specimens>
  )
}

/* ---------- PeriodBar ---------- */

// A fixed today, so the bar draws the same months on every day the gallery is opened.
const TODAY = new Date(2026, 11, 2, 12)
const TWO_MODES: PeriodRules = { modes: ['month', 'year'], ahead: 0 }
const FOUR_MODES: PeriodRules = { modes: ['month', 'year', 'all', 'range'], ahead: 0 }

/** The bar keeps its period in the URL; here it keeps it in the sample, so the gallery's address stays put. */
function PeriodSample({ rules, busy }: { rules: PeriodRules; busy?: boolean }) {
  const [period, setPeriod] = React.useState<Period>({ kind: 'month', month: '2026-12' })
  const state = React.useMemo<PeriodState>(() => ({ period, rules, today: TODAY, setPeriod }), [period, rules])
  return (
    <PeriodContext.Provider value={state}>
      <PeriodBar busy={busy} />
      <p className="mt-2 text-meta text-fg-3">Showing {periodLabel(period)}</p>
    </PeriodContext.Provider>
  )
}

function PeriodBarSample() {
  const [busy, setBusy] = React.useState(false)
  return (
    <Specimens columns={1}>
      <Specimen label="Month and year" note="The months are one list with one tab stop; a month that has not started cannot be picked. On a phone it is one row that opens a sheet." stack>
        <PeriodSample rules={TWO_MODES} busy={busy} />
        <div>
          <Checkbox label="Loading: the progress line shows after 200 ms" checked={busy} onChange={(e) => setBusy(e.target.checked)} />
        </div>
      </Specimen>
      <Specimen label="All four modes: month, year, all time and a range" note="On a phone the mode switch moves into the sheet." stack>
        <PeriodSample rules={FOUR_MODES} />
      </Specimen>
    </Specimens>
  )
}

export function FormsFamily() {
  return (
    <Family id="forms" aside="Validate when the person leaves a field; say what is wrong and what to do">
      <Sheet>
        <Sample
          id="field"
          title="Field and Input"
          about="Field puts the label above the control, the hint and the error under it, and wires them together. Input is 36px with a mouse and 44 on touch, where its text is 16px so a phone does not zoom."
        >
          <FieldSample />
        </Sample>
        <Sample id="textarea" title="Textarea" about="A text box of several lines, in the same box as an Input.">
          <TextareaSample />
        </Sample>
        <Sample id="select" title="Select" about="One of a list, in the same box as an Input, with a chevron on the right.">
          <SelectSample />
        </Sample>
        <Sample id="checkbox" title="Checkbox" about="A choice that is saved with a form. A 20px box in a 24px area, 44 on touch; ticked is an accent fill with a check mark.">
          <CheckboxSample />
        </Sample>
        <Sample id="switch" title="Switch" about="A setting that applies at once. A form saved with a button uses a Checkbox instead.">
          <SwitchSample />
        </Sample>
        <Sample id="radio-group" title="RadioGroup" about="One answer of a few, each on its own line, with real radio inputs. A form answer sits in a Field, whose label names the group.">
          <RadioSample />
        </Sample>
        <Sample id="option-group" title="OptionGroup" about="The big answer buttons of a question: a number key, a title, a one-line trade-off, an optional price and a Recommended badge.">
          <OptionSample />
        </Sample>
        <Sample id="search-field" title="SearchField" about="A search box: a search icon, the text, and a clear button while there is text. Its label is not drawn; the icon and the placeholder show its job.">
          <SearchSample />
        </Sample>
        <Sample id="chip" title="Chip and ChipGroup" about="A 32px pill: a filter that is on or off, one answer of a single group, or a filter already applied with a remove button.">
          <ChipSample />
        </Sample>
        <Sample id="number-field" title="NumberField" about="A number with a minus and a plus button, typed or stepped: weights, sets, portions, hours, days. A text box, never type number, so a comma works and a scroll wheel changes nothing.">
          <NumberSample />
        </Sample>
        <Sample id="scale" title="Scale" about="A rating: numbered boxes in one row, end words under the first and last. Answers that are words, not a range, are a single ChipGroup or a RadioGroup.">
          <ScaleSample />
        </Sample>
        <Sample id="date-field" title="DateField" about="The browser's own date input in the Input box, so a phone shows its native picker. A month or a period is the PeriodBar.">
          <DateSample />
        </Sample>
        <Sample id="time-field" title="TimeField" about="The browser's own time input in the Input box, so a phone shows its native picker. It shows the clock the device is set to.">
          <TimeSample />
        </Sample>
        <Sample id="file-field" title="FileField" about="A dashed drop area with a real file input named by the label. A button that sends the file at once is a FileButton.">
          <FileSample />
        </Sample>
        <Sample id="password-field" title="PasswordField" about="A password box with a Show button inside it, so a typing mistake can be seen before it is sent.">
          <PasswordSample />
        </Sample>
        <Sample id="period-bar" title="PeriodBar" about="The period control of a time-based page, in its sheet's toolbar: a year stepper, the twelve months and the mode switch. The page reads the period with usePeriod.">
          <PeriodBarSample />
        </Sample>
      </Sheet>
    </Family>
  )
}

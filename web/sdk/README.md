# @homehub/sdk

The shared kit every Home Hub module imports (`import { … } from '@homehub/sdk'`): the API client
and `useApi`, the module types (`FeatureModule`), UI primitives and icons. How a module plugs into the
shell is in the repo [README](../../README.md). Everything here is shared by every module, so
keep changes small and backwards compatible.

## The kit

Every screen is built from the same parts, so the Hub reads as one product. The page `/kit` in the
running app shows each part in every state; look there before you build something of your own.

| For | Parts |
|---|---|
| The page | `Page`, `PageHeader`, `Sheet`, `SheetSection`, `SheetGrid` and `Cell`, `SectionHeader`, `Toolbar`, `TabNav`, `Tabs`, `Segmented`, `Split`, `StepFlow`, `ActionBar`, `Calm` |
| Text and data | `Stat`, `Delta`, `Money`, `Private`, `MetaList`, `Facts`, `Rows` and `Row`, `DataTable`, `Badge`, `Count`, `Meter`, `Disclosure`, `Code`, `Kbd`, `CopyField` |
| Actions | `Button`, `IconButton`, `TextLink`, `Menu`, `FileButton`, `PresentToggle` |
| Forms | `Field`, `Input`, `Textarea`, `Select`, `Checkbox`, `Switch`, `RadioGroup`, `OptionGroup`, `SearchField`, `Chip`, `NumberField`, `Scale`, `DateField`, `TimeField`, `FileField`, `PasswordField`, `PeriodBar` |
| Feedback | `Notice`, `toast()`, `Dialog`, `Tooltip`, `Spinner`, `Skeleton`, `EmptyState`, `ErrorState` |
| Home | `Widget` |
| Charts | `ChartFrame`, `ColumnChart`, `LineChart`, `RankBars`, `StackedBar`, `Sparkline`, `Legend`, `vizColor()` |
| Words and numbers | `formatMoney`, `formatNumber`, `formatPercent`, `formatDate`, `formatTime`, `formatAgo`, `formatDuration`, `usePageTitle` |

What every part does for you:

- **Sizes.** Controls are 36 px high with a mouse and 44 px on touch (a coarse pointer, or a window under
  768 px). Write `touch:` for your own touch styles; never type the numbers.
- **States.** A badge, a row or a tab's mark takes `state` (`ok`, `warning`, `error`, `waiting`, `info`,
  `unknown`, `scheduled`) and the kit picks the colour and the icon. Inside `<Calm>` nothing is drawn red.
- **Names.** A control's name is its label. Every part passes `data-*` and `aria-*` on, so a test finds
  it by role, name or test id.
- **Links.** A link outside a sentence (a section's "Show all", a Back link) is a `TextLink standalone`:
  24 px high with a mouse, a 44 px hit area on touch. A link inside a sentence stays the size of its words.
- **Errors.** `ErrorState` stands where the content would be. `size="page"` centres it under an `h2`
  title, or the `h1` with `level={1}` when it stands where the page title would be.
- **Confirms.** A confirm before something that cannot be undone is a `Dialog size="sm"` whose
  `DialogContent` passes `role="alertdialog"` and a `description` (what is lost and what stays).
- **Tokens.** Colours, type roles (`text-micro` to `text-display`), radius and motion are Tailwind
  names from `web/src/index.css`. No hex values, no `text-[13px]`, no opacity suffixes such as `bg-fg/10`.

The design check (`cd web && pnpm design-check`, part of `pnpm lint`) fails on the patterns the system
forbids. A module is enforced once its folder has a `design-check.baseline.json`; without one it is
only reported. `Card`, `CardTitle`, `Section`, `List`, `ListItem`, `Table` and `StatusDot` are the old
parts: they keep working, drawn in the new look.

## Present mode: `usePresentMode()`

One Hub-wide switch that hides amounts while the owner shows the Hub to someone. Every module reads
and sets the same setting.

```tsx
import { usePresentMode } from '@homehub/sdk'

const { on, setOn, toggle } = usePresentMode()
```

- `on` is right on the first render (read from storage), so a page or Home widget never paints a
  real amount first.
- `setOn(true | false)` and `toggle()` change it for every module. `setPresentMode(on)` does the
  same outside React.
- Sync: a change shows at once in every component using the hook, in this tab and in other open
  tabs, and after the page comes back from the background. Pages opened later read it on load.
- Stored per device in localStorage under `PRESENT_MODE_KEY` (`'budget.present'`, `'1'` = on).
- The button is the kit's `<PresentToggle />`, the last action of a page header. The shell listens for
  Shift+P on every page (not while typing; a person can turn the shortcut off on the Account page).
- What to hide: show an amount with `<Money>` or wrap it in `<Private>`, and it is masked while the
  mode is on. `usePrivateText()` does the same for a sentence. A chart takes `private`.

## Badges: a state or a tone

`<Badge state="waiting">Needs approval</Badge>` says the state of a thing: the kit picks the colour and
the icon from the one list in `ui/states.ts`, so "waiting" looks the same in every module.
`<Badge tone="accent">Recommended</Badge>` is for a label that is not a state: `neutral` (the
default), `accent`, `in`, `warn`, `out`. A badge always holds a word; its text passes WCAG AA in every
theme (checked in `web/src/tokens.test.ts`).

## Spaces: `useModuleSpace()`, `SpaceSwitcher`, `SharedWith`, `useWidgetSpace()`

A module whose server side declares `spaces = 'shared'` shows data from the person's private space
or one of their shared spaces ("Home"). The SDK keeps the choice per person and module.

```tsx
const { active, shared, canWrite, setActive } = useModuleSpace('budget') // active: null = private
<SpaceSwitcher moduleId="budget" />   {/* in the header; renders nothing without a shared space */}
<SharedWith moduleId="budget" />      {/* "Shared with Ana"; a viewer also reads "You can look, not change" */}
```

- Requests follow it: `api.*` and `useApi` send `X-Hub-Space: <id>` for the module's active space
  (the module = the segment after `/api/`). Pass `space: 7` or `space: 'private'` to override.
- `useApi` keys are `[path, query ?? null, spaceId]`; on a switch the shell drops every cached module
  answer, so data never shows in the wrong space. Hide write buttons when `canWrite` is false.
- **Home widgets** must pass `space: useWidgetSpace()` to every request (`useApi`, `api.*`,
  `useApiMutation`): a card pinned to a shared space shows that space, other cards the private one.
- Outside React: `getActiveSpace(id)`, `setActiveSpace(id, spaceId | null)`, `resolveSpace(path)`.
- `useHubSession()` / `getHubSession()`: who is signed in (`userId`, `role`, `displayName`,
  `spaces`, `modules`), or null. Only the shell sets it.

## Storage: `userStorage(moduleId, { perSpace? })`

Never call `localStorage`, `sessionStorage` or `indexedDB` in a module: two people share a tablet.
Use storage that belongs to the signed-in person:

```ts
const store = userStorage('tasks')                       // hub:u<userId>:tasks:<name>
const drafts = userStorage('budget', { perSpace: true })  // hub:u<userId>:budget:s<spaceId|p>:<name>
store.set('view', 'week'); store.get('view'); store.remove('view')
window.addEventListener('storage', (e) => { if (e.key === store.key('view')) reload() })
```

- Signed out, `get` gives null and `set`/`remove` do nothing; blocked or full storage is ignored
  the same way. `perSpace` reads the module's active space at the time of each call.
- Old keys without the prefix are not copied: each module decides about its own.
- The core test `web/src/storage-scan.test.ts` fails on raw browser storage in any module file that
  is not in `web/storage-allowlist.json` (device settings and one-time sweeps of old keys only).

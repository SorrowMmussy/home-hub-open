export type { FeatureModule, FeatureNavCount, FeatureNavItem, FeaturePanel, FeatureRoute, FeatureWidget } from './types'
export {
  ApiError,
  api,
  createApiClient,
  isApiError,
  type ApiClient,
  type ApiClientConfig,
  type RequestOptions,
} from './api'
export { PRESENT_MODE_KEY, setPresentMode, usePresentMode, type PresentMode } from './present'
export { useApi, useApiMutation } from './query'
export {
  getHubSession,
  setHubSession,
  subscribeHubSession,
  useHubSession,
  type HubModule,
  type HubModuleSpaces,
  type HubSession,
  type HubSpace,
  type HubSpaceMember,
} from './session'
export {
  WidgetSpaceContext,
  getActiveSpace,
  onActiveSpaceChange,
  resolveSpace,
  setActiveSpace,
  useModuleSpace,
  useWidgetSpace,
  type ModuleSpace,
} from './spaces'
export { userStorage, type UserStorage } from './storage'
export { SharedWith, SpaceSwitcher, joinNames } from './ui/spaces'
export { cn } from './ui/cn'
export { Icon, iconNames, type IconProps, type IconSize } from './ui/icons'
export { STATES, stateLook, type StateName, type Tone } from './ui/states'

// Page structure
export {
  Calm,
  Card,
  CardTitle,
  Cell,
  Page,
  PageHeader,
  Section,
  SectionHeader,
  Sheet,
  SheetGrid,
  SheetSection,
  Toolbar,
  ToolbarSpacer,
  type CellProps,
  type PageHeaderProps,
  type PageProps,
  type SheetGridProps,
} from './ui/page'
export { Split, SplitItem, type SplitItemProps, type SplitProps } from './ui/split'
export { ActionBar, StepFlow, type ActionBarProps, type StepFlowProps } from './ui/step-flow'
export { Segmented, TabNav, Tabs, TabsContent, TabsList, TabsTrigger, type SegmentedOption, type SegmentedProps, type TabExtras, type TabNavItem } from './ui/nav'

// Text and data
export {
  Badge,
  Code,
  CopyField,
  Count,
  Delta,
  Disclosure,
  Facts,
  Kbd,
  List,
  ListItem,
  MetaList,
  Meter,
  Money,
  Private,
  Row,
  Rows,
  Stat,
  StatusDot,
  Table,
  TBody,
  TD,
  TH,
  THead,
  TR,
  usePrivateText,
  type BadgeProps,
  type CopyFieldProps,
  type CountProps,
  type CountTone,
  type DisclosureProps,
  type Fact,
  type MeterProps,
  type MoneyProps,
  type PrivateProps,
  type RowProps,
  type StatProps,
} from './ui/data'
export { DataTable, type DataTableColumn, type DataTableProps, type DataTableRowHooks, type DataTableSort } from './ui/data-table'
export {
  formatAgo,
  formatCents,
  formatDate,
  formatDuration,
  formatMoney,
  formatNumber,
  formatPercent,
  formatTime,
  type DateInput,
  type DateKind,
  type DateOptions,
  type MoneyOptions,
  type SignDisplay,
} from './ui/format'

// Actions
export {
  Button,
  FileButton,
  IconButton,
  Menu,
  MenuItem,
  MenuSeparator,
  PresentBadge,
  PresentToggle,
  TextLink,
  focusRing,
  focusRingInset,
  useFilePicker,
  type ButtonProps,
  type FileButtonProps,
  type IconButtonProps,
  type MenuItemProps,
  type MenuProps,
  type PresentToggleProps,
  type TextLinkProps,
} from './ui/actions'

// Forms
export {
  Checkbox,
  Chip,
  ChipGroup,
  Field,
  Input,
  Label,
  RadioGroup,
  SearchField,
  Select,
  Switch,
  Textarea,
  type CheckboxProps,
  type ChipGroupProps,
  type ChipProps,
  type FieldProps,
  type FieldTexts,
  type InputProps,
  type RadioGroupProps,
  type RadioOption,
  type SearchFieldProps,
  type SelectOption,
  type SelectProps,
  type SwitchProps,
} from './ui/forms'

export {
  DateField,
  FileField,
  NumberField,
  Option,
  OptionGroup,
  Scale,
  TimeField,
  type DateFieldProps,
  type FileFieldProps,
  type NumberFieldProps,
  type OptionGroupProps,
  type OptionProps,
  type ScaleProps,
  type TimeFieldProps,
} from './ui/fields'

export { PasswordField, type PasswordFieldProps } from './ui/password'

// The period bar and its URL rules
export { PeriodBar, PeriodContext, usePeriod, usePeriodSwipe, useSwipe, type PeriodBarProps, type PeriodOptions, type PeriodState, type SwipeHandlers } from './ui/period'
export {
  fitPeriod,
  periodLabel,
  periodMonth,
  periodParams,
  periodRange,
  periodShortLabel,
  periodYear,
  readPeriod,
  stepPeriod,
  withPeriod,
  type DateRange,
  type Period,
  type PeriodMode,
  type PeriodRules,
} from './ui/period-lib'

// Feedback
export {
  Dialog,
  DialogActions,
  DialogClose,
  DialogContent,
  DialogTrigger,
  EmptyState,
  ErrorState,
  Notice,
  Skeleton,
  SkeletonRows,
  SkeletonStat,
  Spinner,
  Toaster,
  Tooltip,
  TooltipProvider,
  dismissToast,
  toast,
  type DialogContentProps,
  type EmptyStateProps,
  type ErrorStateProps,
  type NoticeProps,
  type ToastOptions,
} from './ui/feedback'

// Home widgets
export { Widget, WidgetFrameContext, type WidgetFrame, type WidgetProps } from './ui/widget'

// Charts
export {
  ChartFrame,
  ColumnChart,
  Legend,
  LineChart,
  RankBars,
  Sparkline,
  StackedBar,
  vizColor,
  type ChartColor,
  type ChartFrameProps,
  type ChartTable,
  type ChartTableColumn,
  type ColumnChartProps,
  type ColumnDatum,
  type ColumnSeries,
  type LabelForm,
  type LegendItem,
  type LegendProps,
  type LineChartProps,
  type LinePoint,
  type LineReference,
  type LineSeries,
  type Mark,
  type MarkAttributes,
  type MarkKind,
  type MarkProps,
  type RankBarsProps,
  type RankRow,
  type SparklineProps,
  type StackedBarProps,
  type StackedPart,
  type VizColor,
  type VizName,
} from './ui/charts'

// Hooks
export { useIsDesktop, useIsPhone, useIsTouch, useIsXl } from './ui/hooks'
export { pageTitle, usePageTitle } from './ui/title'

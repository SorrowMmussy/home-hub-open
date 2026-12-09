import { createContext, useContext } from 'react'

/*
 * Small contexts that several kit files share. They live here so the family files
 * (actions, data, forms, feedback, page) can read them without importing each other.
 */

/** True inside `<Calm>`: error states are drawn in the warning colours. */
export const CalmContext = createContext(false)
export const useCalm = (): boolean => useContext(CalmContext)

/** True inside a dialog. There a `danger` button is the solid confirm; elsewhere it keeps the soft look. */
export const InDialogContext = createContext(false)

/**
 * The heading level of the next titled part: a `Section`, `SheetSection` or `Cell`
 * with a title draws that level and hands the next one down, so levels follow the nesting.
 */
export const HeadingLevelContext = createContext<2 | 3 | 4 | 5 | 6>(2)
export const nextLevel = (level: 2 | 3 | 4 | 5 | 6): 2 | 3 | 4 | 5 | 6 => (level < 6 ? ((level + 1) as 3 | 4 | 5 | 6) : 6)

/** True below a kit `TooltipProvider`, so a lone `Tooltip` (a module's unit test) can bring its own. */
export const TooltipReadyContext = createContext(false)

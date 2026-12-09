/** Theme registry. Colors live in CSS (index.css for light/dark, themes.css for the rest), keyed by id. */

export type ThemeGroup = 'Default' | 'Light' | 'Dark' | 'Extras'
export type BaseMode = 'light' | 'dark'

export type ThemeDef = {
  /** Stored in localStorage and set as data-theme on <html>. */
  id: string
  name: string
  group: ThemeGroup
  /** Drives Tailwind's .dark class and color-scheme. */
  base: BaseMode
}

/** "Follow system" is a preference, not a palette: it resolves to 'light' or 'dark'. */
export const SYSTEM_ID = 'system'
export const DEFAULT_THEME_ID = 'dark'

export const GROUPS: ThemeGroup[] = ['Default', 'Light', 'Dark', 'Extras']

const light = (id: string, name: string): ThemeDef => ({ id, name, group: 'Light', base: 'light' })
const dark = (id: string, name: string, group: ThemeGroup = 'Dark'): ThemeDef => ({
  id,
  name,
  group,
  base: 'dark',
})

export const THEMES: ThemeDef[] = [
  { id: 'light', name: 'Default light', group: 'Default', base: 'light' },
  { id: 'dark', name: 'Default dark', group: 'Default', base: 'dark' },
  light('sage', 'Sage'),
  light('apricot', 'Apricot'),
  light('lavender', 'Lavender'),
  light('sky', 'Sky'),
  light('rose', 'Rose'),
  light('sand', 'Sand'),
  dark('ember', 'Ember'),
  dark('ruby', 'Ruby'),
  dark('forest', 'Forest'),
  dark('midnight', 'Midnight'),
  dark('violet', 'Violet'),
  dark('copper', 'Copper'),
  dark('slate', 'Slate'),
  dark('teal', 'Teal'),
  dark('amber', 'Amber'),
  dark('indigo', 'Indigo'),
  dark('aurora', 'Aurora', 'Extras'),
  dark('nebula', 'Nebula', 'Extras'),
]

export const SYSTEM_NAME = 'Follow system'

export function findTheme(id: string | null | undefined): ThemeDef | undefined {
  return THEMES.find((t) => t.id === id)
}

/** A stored value is valid if it is a known id or 'system'. Anything else falls back to the default. */
export function normalizeThemeId(value: string | null | undefined): string {
  if (value === SYSTEM_ID || findTheme(value)) return value as string
  return DEFAULT_THEME_ID
}

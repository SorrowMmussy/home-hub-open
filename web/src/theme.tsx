import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import type { ReactNode } from 'react'
import { SYSTEM_ID, findTheme, normalizeThemeId, type ThemeDef } from './themes'

/** A theme id from the registry, or 'system'. */
export type Theme = string
export const THEME_KEY = 'hh-theme'
const DARK_QUERY = '(prefers-color-scheme: dark)'

export function readTheme(): Theme {
  try {
    return normalizeThemeId(localStorage.getItem(THEME_KEY))
  } catch {
    return normalizeThemeId(null) // storage blocked
  }
}

function systemPrefersDark(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia(DARK_QUERY).matches
}

/** The palette actually shown: 'system' becomes 'light' or 'dark'. */
export function resolveTheme(theme: Theme, prefersDark: boolean): ThemeDef {
  const resolved = theme === SYSTEM_ID ? (prefersDark ? 'dark' : 'light') : theme
  return findTheme(resolved) ?? findTheme('dark')!
}

function applyTheme(def: ThemeDef) {
  const root = document.documentElement
  root.dataset.theme = def.id
  root.classList.toggle('dark', def.base === 'dark')
  root.style.colorScheme = def.base
}

type ThemeContextValue = {
  /** The chosen preference: a theme id or 'system'. */
  theme: Theme
  /** The palette in effect (differs from `theme` only for 'system'). */
  resolved: ThemeDef
  setTheme: (id: Theme) => void
}

const ThemeContext = createContext<ThemeContextValue | null>(null)

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setThemeState] = useState<Theme>(readTheme)
  const [prefersDark, setPrefersDark] = useState(systemPrefersDark)

  // Track the OS setting live, but only while following it.
  useEffect(() => {
    if (theme !== SYSTEM_ID || typeof window.matchMedia !== 'function') return
    const mql = window.matchMedia(DARK_QUERY)
    const onChange = (e: MediaQueryListEvent) => setPrefersDark(e.matches)
    mql.addEventListener('change', onChange)
    return () => mql.removeEventListener('change', onChange)
  }, [theme])

  const resolved = resolveTheme(theme, prefersDark)
  useEffect(() => applyTheme(resolved), [resolved])

  const setTheme = useCallback((id: Theme) => {
    const next = normalizeThemeId(id)
    // Not tracked while another theme is active, so re-read it when switching to 'system'.
    if (next === SYSTEM_ID) setPrefersDark(systemPrefersDark())
    setThemeState(next)
    try {
      localStorage.setItem(THEME_KEY, next)
    } catch {
      /* storage blocked: the choice lasts for this visit only */
    }
  }, [])

  const value = useMemo(() => ({ theme, resolved, setTheme }), [theme, resolved, setTheme])
  return <ThemeContext.Provider value={value}>{children}</ThemeContext.Provider>
}

export function useTheme() {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme must be used inside ThemeProvider')
  return ctx
}

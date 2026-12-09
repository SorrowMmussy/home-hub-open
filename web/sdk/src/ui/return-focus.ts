/*
 * Where focus goes back to after a dialog that a menu item opened. The item is gone when the dialog
 * closes, so a menu notes its trigger here as one of its items is picked, and the dialog that opens next
 * takes it. Without this the keyboard would land on the top of the page ("focus returns").
 */

let noted: { element: HTMLElement; at: number } | null = null

/** A menu says which element opened it, as one of its items is picked. */
export function noteMenuTrigger(element: HTMLElement | null): void {
  noted = element ? { element, at: Date.now() } : null
}

/**
 * What a dialog that opens now gives focus back to when it closes: the trigger of the menu it was opened
 * from, or whatever has focus. The note is used once, and only while focus is still in or on that menu.
 */
export function focusOrigin(): Element | null {
  const active = document.activeElement
  const menu = noted
  noted = null
  if (menu && menu.element.isConnected && Date.now() - menu.at < 1000) {
    const fromMenu = active === null || active === document.body || active === menu.element || active.closest('[role="menu"]') !== null
    if (fromMenu) return menu.element
  }
  return active
}

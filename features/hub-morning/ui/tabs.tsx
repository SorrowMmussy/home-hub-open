// The tab row every Morning page shares. Its own file, so today.tsx and frame.tsx never import each other.
import { TabNav } from '@homehub/sdk'

export function MorningTabs() {
  return (
    <TabNav
      label="Morning"
      items={[
        { to: '/morning', label: 'Today', end: true },
        { to: '/morning/history', label: 'History' },
        { to: '/morning/settings', label: 'Settings' },
      ]}
    />
  )
}

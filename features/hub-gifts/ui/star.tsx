// A person's star: one tap in the Birthdays list and on Home, and beside the name in the person dialog.
// It is the kit's icon button, pressed while the person is starred. The filled star lies over the
// button's own outline and grows in when the star goes on.
import { Icon, IconButton, cn } from '@homehub/sdk'
import { starLabel } from './birthdays-lib'

export type StarToggleProps = {
  /** Whose star it is: the button is named "Star Mila", and "Unstar Mila" once it is on. */
  name: string
  on: boolean
  onChange: (on: boolean) => void
  /** Spacing only. */
  className?: string
}

/**
 * Pulls an icon button at the end of a line out by its own padding (8px, 12px on touch), so the icon
 * itself ends where the line ends, like the close button of a dialog.
 */
export const toEdge = '-mr-2 touch:-mr-3'

export function StarToggle({ name, on, onChange, className }: StarToggleProps) {
  return (
    <span className={cn('relative inline-flex shrink-0', className)} data-star={on ? 'on' : 'off'}>
      <IconButton
        icon="star"
        label={starLabel(name, on)}
        aria-pressed={on}
        // On: the outline takes the accent too, so nothing grey shows around the fill.
        className={on ? 'text-accent hover:text-accent' : undefined}
        onClick={(event) => {
          // The star is its own thing: a tap never reaches the row around it.
          event.stopPropagation()
          onChange(!on)
        }}
      />
      {/* Opacity and scale only, over the kit's "small things appear" time. With reduced motion the kit
          keeps the fade and drops the growing. */}
      <span
        aria-hidden="true"
        className={cn(
          'pointer-events-none absolute inset-0 grid place-items-center text-accent transition-[opacity,scale] duration-(--dur-2)',
          on ? 'scale-100 opacity-100' : 'scale-50 opacity-0',
        )}
      >
        <Icon name="star" className="fill-current" />
      </span>
    </span>
  )
}

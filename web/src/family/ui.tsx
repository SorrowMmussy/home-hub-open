import { Button, CopyField, Dialog, DialogActions, DialogContent, Notice } from '@homehub/sdk'
import { lifetime, type MadeLink } from './api'

/** The shortest password the Hub takes. */
export const MIN_PASSWORD = 12

/** A yes/no question before something that cannot be undone from here. The title names the thing. */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  body,
  confirm,
  onConfirm,
  pending,
  error,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  body: string
  confirm: string
  onConfirm: () => void
  pending?: boolean
  error?: string | null
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* An alert dialog: it interrupts before something that cannot be undone, and its message is read with it. */}
      <DialogContent role="alertdialog" title={title} description={body} size="sm">
        {error ? <Notice tone="out">{error}</Notice> : null}
        <DialogActions>
          <Button variant="secondary" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button variant="danger" onClick={onConfirm} loading={pending}>
            {confirm}
          </Button>
        </DialogActions>
      </DialogContent>
    </Dialog>
  )
}

/** The link just made gets focus, so it is read out and Copy is one Tab away (WCAG 4.1.3, 2.4.3). */
const focusLink = (box: HTMLDivElement | null) => box?.querySelector<HTMLElement>('textarea, input')?.focus()

/**
 * A link that is shown exactly once: the full URL with Copy, and Share where the phone offers it. The
 * token lives only in the parent's state; closing this drops it for good. It takes focus when it shows;
 * `onClose` puts focus back where the person asked for the link, because Done goes with the box.
 */
export function LinkReveal({ link, label, onClose }: { link: MadeLink; label: string; onClose: () => void }) {
  const url = `${window.location.origin}${link.path}`
  const canShare = typeof navigator !== 'undefined' && typeof navigator.share === 'function'
  return (
    <div ref={focusLink} data-testid="link-reveal" className="flex flex-col gap-3 rounded-lg bg-surface-2 p-4">
      <p className="font-medium text-fg">{label}</p>
      <CopyField
        label="Link"
        labelHidden
        multiline
        value={url}
        hint={`Works once, ${lifetime(link.expires_at)}. You will not see it again.`}
      />
      <div className="flex flex-wrap gap-2">
        {canShare ? (
          <Button
            variant="secondary"
            icon="share-2"
            onClick={() => void navigator.share({ title: 'Home Hub', url }).catch(() => undefined)}
          >
            Share
          </Button>
        ) : null}
        <Button variant="secondary" onClick={onClose}>
          Done
        </Button>
      </div>
    </div>
  )
}

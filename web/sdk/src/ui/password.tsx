import * as React from 'react'
import { focusRing } from './actions'
import { cn } from './cn'
import { Field, type FieldTexts } from './field'
import { Input } from './forms'

export type PasswordFieldProps = FieldTexts &
  Omit<React.InputHTMLAttributes<HTMLInputElement>, 'type' | 'autoComplete'> & {
    /**
     * `current-password` where the person signs in or proves who they are, `new-password` where they
     * choose one. Required, so a password manager fills and saves the right box.
     */
    autoComplete: 'current-password' | 'new-password'
  }

/**
 * A password box with a "Show" button inside it, so a typing mistake can be seen before it is sent.
 * It is a self-labelled field like `SearchField`. The box stays a password box until "Show" is pressed,
 * and goes back to one when the form is sent, so the password is never left readable on the screen.
 */
export const PasswordField = React.forwardRef<HTMLInputElement, PasswordFieldProps>(function PasswordField(
  { label, hint, error, optional, labelHidden, id, className, disabled, ...props },
  ref,
) {
  const [shown, setShown] = React.useState(false)
  const box = React.useRef<HTMLSpanElement | null>(null)
  // Sending the form hides the password again: the page that follows must not show it.
  React.useEffect(() => {
    const form = box.current?.closest('form')
    if (!form) return
    const hide = () => setShown(false)
    form.addEventListener('submit', hide)
    return () => form.removeEventListener('submit', hide)
  }, [])
  return (
    <Field label={label} hint={hint} error={error} optional={optional} labelHidden={labelHidden} id={id} className={className}>
      <span ref={box} className="relative block">
        <Input
          ref={ref}
          type={shown ? 'text' : 'password'}
          disabled={disabled}
          // Room for the button, and no spelling help on a password that is shown.
          className="pr-16"
          spellCheck={false}
          autoCapitalize="none"
          autoCorrect="off"
          {...props}
        />
        <button
          type="button"
          data-hit-area=""
          disabled={disabled}
          onClick={() => setShown(!shown)}
          className={cn(
            'absolute inset-y-0 right-1 my-auto inline-flex h-7 cursor-pointer items-center rounded-md px-2 text-meta font-medium text-fg-2 transition-colors',
            'hover:bg-hover hover:text-fg active:bg-press disabled:pointer-events-none disabled:opacity-50 touch:h-9',
            // 36 drawn on touch, 44 to hit: the field around it is 44 high.
            "touch:after:absolute touch:after:-inset-1 touch:after:content-['']",
            focusRing,
          )}
        >
          {shown ? 'Hide' : 'Show'}
          {/* Its own text node: a space inside the hidden span would be trimmed from the name. */}{' '}
          <span className="sr-only">password</span>
        </button>
        {/* Says the change to a screen reader; the button's own name already changed. */}
        <span role="status" className="sr-only">
          {shown ? 'The password is shown' : ''}
        </span>
      </span>
    </Field>
  )
})

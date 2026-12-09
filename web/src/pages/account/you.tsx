import { Badge, Button, Facts, Field, Input, Notice, SheetSection, Switch, toast } from '@homehub/sdk'
import { useQueryClient } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { nameOf, setMe, type Me } from '../../auth'
import { calls, isStatus, useAction } from '../../family/api'
import { presentShortcut } from '../../shell/present-shortcut'
import { failMessage } from './fail'

/** The name form: saved with its button, said with a toast. */
function NameForm({ me }: { me: Me }) {
  const qc = useQueryClient()
  const [name, setName] = useState(nameOf(me))
  // The empty-name error waits for a press of Save, so clearing the box to type a new name is not an error.
  const [checked, setChecked] = useState(false)
  const inputRef = useRef<HTMLInputElement | null>(null)
  const rename = useAction(calls.rename)
  const trimmed = name.trim()
  const changed = trimmed !== nameOf(me)

  async function onSubmit(event: FormEvent) {
    event.preventDefault()
    setChecked(true)
    if (!trimmed) {
      inputRef.current?.focus()
      return
    }
    if (!changed || rename.pending) return
    const result = await rename.run(trimmed)
    if (result.ok) {
      setMe(qc, result.data)
      setName(nameOf(result.data))
      setChecked(false)
      toast('Name saved')
    }
  }

  const error = checked && !trimmed ? 'A name cannot be empty.' : isStatus(rename.error, 422) ? 'Use 1 to 64 letters, no special characters.' : null
  return (
    <form onSubmit={onSubmit} aria-label="Your name" noValidate className="flex max-w-md flex-col items-start gap-4">
      <Field label="Name" hint="How others in the household see you." error={error} className="w-full">
        <Input ref={inputRef} name="display-name" autoComplete="name" maxLength={64} value={name} onChange={(e) => setName(e.target.value)} />
      </Field>
      {rename.error != null && !isStatus(rename.error, 422) ? (
        <Notice tone="out" className="w-full">
          {failMessage(rename.error)}
        </Notice>
      ) : null}
      {/* Disabled only while there is nothing new to save; an empty name gets its error on the press. */}
      <Button type="submit" variant="secondary" disabled={!!trimmed && !changed} loading={rename.pending}>
        Save name
      </Button>
    </form>
  )
}

/**
 * The switch behind the shell's Shift+P (WCAG 2.1.4: a letter shortcut can be turned off). It applies
 * at once and is kept for this person on this device.
 */
function ShortcutSwitch() {
  const [on, setOn] = useState(() => presentShortcut.on())
  return (
    <Switch
      data-testid="present-shortcut"
      label="Shift+P turns Present mode on and off"
      description="Present mode hides amounts while others can see your screen. Kept on this device."
      checked={on}
      onChange={(e) => {
        presentShortcut.set(e.target.checked)
        setOn(e.target.checked)
      }}
    />
  )
}

/** "You": the name, the username, the role as a quiet badge, and the Present mode shortcut. */
export function YouSection({ me }: { me: Me }) {
  return (
    <SheetSection title="You">
      <div className="flex flex-col gap-6">
        <NameForm me={me} />
        {/* As wide as the name form above, so the values line up near their labels. */}
        <div className="max-w-md">
          <Facts
            items={[
              { label: 'Username', value: me.username },
              { label: 'Role', value: <Badge>{me.role === 'owner' ? 'Owner' : 'Adult'}</Badge> },
            ]}
          />
        </div>
        <ShortcutSwitch />
      </div>
    </SheetSection>
  )
}

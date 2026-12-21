import { useState } from 'react';
import type { components } from '@/gen/alerts-api';
import type { Command } from '@/lib/shortcuts';
import type { PopupName } from './commands';

/** Which popup is open. It belongs to one incident and closes with it, or once its command has nothing to act on. */
export function usePopup(
  incident: components['schemas']['Incident'] | undefined,
  unavailable: ReadonlySet<Command>,
) {
  const [open, setOpen] = useState<{ name: PopupName; id: string } | null>(null);
  const valid = open !== null && open.id === incident?.id && !unavailable.has(open.name);
  // Forgotten, not just hidden: it must not open by itself when the next alarm clears.
  if (open && !valid) setOpen(null);
  const setPopup = (name: PopupName | null) => setOpen(name && incident ? { name, id: incident.id } : null);
  return { popup: valid ? open.name : null, setPopup };
}

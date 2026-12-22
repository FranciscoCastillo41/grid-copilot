import { useEffect, useEffectEvent } from 'react';
import { type Command, shortcuts } from '@/lib/shortcuts';

type Handlers = Partial<Record<Command, () => void>>;

/** How long after the first key of a sequence (`G` then `A`) the second still counts. */
const SEQUENCE_MS = 1000;
/** Holding these keeps moving. Holding any other key acts once: a held `A` must not acknowledge a second alarm. */
const REPEATABLE = new Set(['j', 'k']);

const commands = Object.entries(shortcuts) as [Command, (typeof shortcuts)[Command]][];

function describeKey(event: KeyboardEvent): string {
  const mod = event.metaKey || event.ctrlKey ? 'mod+' : '';
  return mod + event.key.toLowerCase();
}

const isTyping = (target: EventTarget | null) =>
  target instanceof HTMLElement &&
  (target.isContentEditable ||
    target.matches('input:not([type="radio"], [type="checkbox"]), textarea, select'));

/** Keys that the focused thing already uses: Enter on a button presses it, and an open overlay owns them all. */
function belongsToFocus(event: KeyboardEvent, key: string): boolean {
  const target = event.target instanceof Element ? event.target : null;
  if (document.querySelector('[role="dialog"]')) return true;
  if (key.startsWith('mod+')) return false;
  return isTyping(target) || (key === 'enter' && target?.closest('button, a') !== null);
}

/** The only global key listener (standard 07). Runs the handler of the shortcut typed, if the screen has one. */
export function useKeymap(handlers: Handlers): void {
  const run = useEffectEvent((command: Command) => {
    const handler = handlers[command];
    handler?.();
    return handler !== undefined;
  });

  useEffect(() => {
    let first: { key: string; at: number } | null = null;
    const onKeyDown = (event: KeyboardEvent) => {
      const key = describeKey(event);
      const held = event.repeat && !REPEATABLE.has(key);
      if (event.defaultPrevented || event.altKey || held || belongsToFocus(event, key)) return;
      const sequence = first && event.timeStamp - first.at < SEQUENCE_MS ? `${first.key} ${key}` : null;
      const match =
        commands.find(([, shortcut]) => shortcut.keys === sequence) ??
        commands.find(([, shortcut]) => shortcut.keys === key);
      first = null;
      if (match) {
        if (run(match[0])) event.preventDefault();
      } else if (commands.some(([, shortcut]) => shortcut.keys.startsWith(`${key} `))) {
        first = { key, at: event.timeStamp };
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);
}

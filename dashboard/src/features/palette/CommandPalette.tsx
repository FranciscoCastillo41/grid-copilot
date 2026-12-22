import * as Dialog from '@radix-ui/react-dialog';
import { type KeyboardEvent, type ReactNode, useId, useRef, useState } from 'react';
import { fuzzyScore } from '@/lib/fuzzy';
import { Kbd } from '@/ui/Kbd';
import styles from './CommandPalette.module.css';

const GROUPS = ['Actions', 'Go to', 'Alarms', 'Plants', 'Tags'] as const;
const PER_GROUP = 12;

export type PaletteItem = {
  id: string;
  group: (typeof GROUPS)[number];
  label: string;
  /** An alarm's priority. */
  mark?: ReactNode;
  /** Quiet text after the label: plant, state. */
  detail?: string;
  keys?: string;
  /** A plant has dozens of tags: twelve of them mean nothing until something is typed. */
  typedOnly?: boolean;
  run: () => void;
};

type Props = {
  items: readonly PaletteItem[];
  onClose: () => void;
  /** Puts the focus back where it was before the palette opened. */
  returnFocus: () => void;
};

function search(items: readonly PaletteItem[], query: string): PaletteItem[] {
  const scored = items.flatMap((item) => {
    if (item.typedOnly && query === '') return [];
    const score = fuzzyScore(query, `${item.label} ${item.detail ?? ''}`);
    return score === null ? [] : [{ item, score }];
  });
  return GROUPS.flatMap((group) =>
    scored
      .filter(({ item }) => item.group === group)
      .sort((a, b) => a.score - b.score)
      .slice(0, PER_GROUP)
      .map(({ item }) => item),
  );
}

/** Every command in the console, by name (DESIGN.md 8.6). Mounted only while open. */
export function CommandPalette({ items, onClose, returnFocus }: Props) {
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const listId = useId();
  const found = search(items, query);
  const optionId = (index: number) => `${listId}-${index}`;

  // The command runs once the palette has given the focus back, so one that moves the focus has the last word.
  const chosen = useRef<PaletteItem | null>(null);
  const run = (item: PaletteItem | undefined) => {
    if (!item) return;
    chosen.current = item;
    onClose();
  };
  const onKeyDown = (event: KeyboardEvent) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step !== undefined && found.length > 0) {
      event.preventDefault();
      const next = (active + step + found.length) % found.length;
      setActive(next);
      document.getElementById(optionId(next))?.scrollIntoView({ block: 'nearest' });
    } else if (event.key === 'Enter') {
      event.preventDefault();
      run(found[active]);
    }
  };

  return (
    <Dialog.Root open onOpenChange={onClose}>
      <Dialog.Portal>
        <Dialog.Overlay className={styles.scrim} />
        <Dialog.Content
          className={styles.palette}
          aria-describedby={undefined}
          onCloseAutoFocus={(event) => {
            event.preventDefault();
            returnFocus();
            chosen.current?.run();
          }}
        >
          <Dialog.Title className="visually-hidden">Command palette</Dialog.Title>
          <input
            className={styles.input}
            role="combobox"
            aria-label="Search commands, alarms, tags and plants"
            aria-expanded="true"
            aria-controls={listId}
            {...(found.length > 0 ? { 'aria-activedescendant': optionId(active) } : {})}
            placeholder="Type a command, tag or plant"
            value={query}
            onChange={(event) => {
              setQuery(event.currentTarget.value);
              setActive(0);
            }}
            onKeyDown={onKeyDown}
          />
          <div id={listId} role="listbox" aria-label="Results" className={styles.results}>
            {found.map((item, index) => (
              <div key={item.id} role="presentation">
                {item.group === found[index - 1]?.group ? null : (
                  <div role="presentation" className={styles.group}>
                    {item.group}
                  </div>
                )}
                {/* biome-ignore lint/a11y/useKeyWithClickEvents: the combobox input owns the keys */}
                <div
                  id={optionId(index)}
                  role="option"
                  tabIndex={-1}
                  aria-selected={index === active}
                  className={styles.option}
                  onClick={() => run(item)}
                  onPointerMove={() => setActive(index)}
                >
                  {item.mark}
                  <span>{item.label}</span>
                  <span className={styles.detail}>{item.detail}</span>
                  {item.keys ? <Kbd keys={item.keys} /> : null}
                </div>
              </div>
            ))}
          </div>
          {found.length === 0 ? <p className={styles.none}>Nothing matches "{query}".</p> : null}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

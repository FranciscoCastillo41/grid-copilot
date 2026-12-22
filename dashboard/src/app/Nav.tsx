import type { UseQueryResult } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import type { components } from '@/gen/alerts-api';
import { isSectionKey, type SectionKey } from '@/lib/feed';
import { alarmKey } from '@/lib/incidents';
import type { Command } from '@/lib/shortcuts';
import { shortcuts } from '@/lib/shortcuts';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import styles from './Nav.module.css';
import { NavItem } from './NavItem';

type Schemas = components['schemas'];
type Props = {
  plants: UseQueryResult<Schemas['Plant'][]>;
  stalePlants: ReadonlySet<string>;
  /** Undefined until the list has been read: then no count is shown, because "0" would be a claim. */
  incidents: readonly Schemas['Incident'][] | undefined;
  /** The list holds only the newest cleared alarms. */
  moreCleared: boolean;
  view: SectionKey | null;
  plant: string | null;
  /** Whether the handover is open. */
  handover: boolean;
  folded: boolean;
  handlers: Pick<Record<Command, () => void>, 'palette' | 'help' | 'sidebar' | 'goOverview' | 'goHandover'>;
  onView: (view: SectionKey | null) => void;
  onPlant: (plant: string) => void;
  children: ReactNode;
};

const VIEWS = [
  { view: null, label: 'Active alarms', icon: 'active' },
  { view: 'open', label: 'New', icon: 'open' },
  { view: 'acknowledged', label: 'Acknowledged', icon: 'acknowledged' },
  { view: 'cleared', label: 'Cleared', icon: 'cleared' },
  { view: 'resolved', label: 'Resolved', icon: 'resolved' },
] as const;

/** The sidebar: alarm views with counts, every plant with its worst alarm and data health, who is on shift. */
export function Nav(props: Props) {
  const {
    plants,
    stalePlants,
    incidents,
    moreCleared,
    view,
    plant: chosen,
    handover,
    folded,
    handlers,
  } = props;
  const active = incidents?.filter((i) => isSectionKey(i.status));
  return (
    <nav className={`${styles.nav} ${folded ? styles.folded : ''}`} aria-label="Console">
      <NavItem icon="search" label="Search" shortcut={shortcuts.palette.keys} onClick={handlers.palette} />
      <NavItem
        icon="overview"
        label="Overview"
        shortcut={shortcuts.goOverview.keys}
        onClick={handlers.goOverview}
      />
      <NavItem
        icon="handover"
        label="Shift handover"
        shortcut={shortcuts.goHandover.keys}
        current={handover}
        onClick={handlers.goHandover}
      />
      <h2 className={styles.heading}>Alarms</h2>
      {VIEWS.map(({ view: target, label, icon }) => {
        // Resolved alarms are history: nobody is waiting on them, so they carry no count.
        const count =
          target === 'resolved'
            ? undefined
            : target === null
              ? active?.length
              : active?.filter((i) => i.status === target).length;
        const more = moreCleared && (target === null || target === 'cleared') ? '+' : '';
        return (
          <NavItem
            key={label}
            icon={icon}
            label={label}
            current={!handover && chosen === null && view === target}
            onClick={() => props.onView(target)}
          >
            {count === undefined ? null : (
              <span className={styles.count}>
                {count}
                {more}
              </span>
            )}
          </NavItem>
        );
      })}
      <h2 className={styles.heading}>Plants</h2>
      {plants.data ? null : (
        <p className={styles.note}>
          {plants.isError ? <AlarmGlyph alarm="stale" /> : null}
          <span className={styles.label}>{plants.isError ? 'Not loaded' : 'Loading'}</span>
        </p>
      )}
      <ul className={styles.plants}>
        {plants.data?.map((plant) => {
          const going = active?.filter((i) => i.plant === plant.id && i.status !== 'cleared') ?? [];
          const worst = going.find((i) => i.severity === 'high') ?? going[0];
          return (
            <li key={plant.id}>
              <NavItem
                icon="plant"
                mark={worst ? <AlarmGlyph alarm={alarmKey(worst.severity)} /> : undefined}
                label={plant.id}
                current={!handover && chosen === plant.id}
                onClick={() => props.onPlant(plant.id)}
              >
                {stalePlants.has(plant.id) ? <AlarmGlyph alarm="stale" /> : null}
                {going.length > 0 ? <span className={styles.count}>{going.length}</span> : null}
              </NavItem>
            </li>
          );
        })}
      </ul>
      <NavItem icon="keyboard" label="Shortcuts" shortcut={shortcuts.help.keys} onClick={handlers.help} />
      <NavItem
        icon="sidebar"
        label={folded ? 'Unfold sidebar' : 'Fold sidebar'}
        shortcut={shortcuts.sidebar.keys}
        onClick={handlers.sidebar}
      />
      {props.children}
    </nav>
  );
}

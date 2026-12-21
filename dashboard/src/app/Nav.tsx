import type { ReactNode } from 'react';
import type { components } from '@/gen/alerts-api';
import { isSectionKey, type SectionKey } from '@/lib/feed';
import { plantFreshness } from '@/lib/freshness';
import { alarmKey } from '@/lib/incidents';
import type { Command } from '@/lib/shortcuts';
import { shortcuts } from '@/lib/shortcuts';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import { useNow } from '@/ui/useNow';
import styles from './Nav.module.css';
import { NavItem } from './NavItem';

type Schemas = components['schemas'];
type Props = {
  plants: readonly Schemas['Plant'][];
  answeredAt: number;
  incidents: readonly Schemas['Incident'][];
  view: SectionKey | null;
  plant: string | null;
  folded: boolean;
  handlers: Pick<Record<Command, () => void>, 'palette' | 'help' | 'sidebar' | 'goOverview'>;
  onView: (view: SectionKey | null) => void;
  onPlant: (plant: string) => void;
  children: ReactNode;
};

const VIEWS = [
  { view: null, label: 'Active alarms', icon: 'active' },
  { view: 'open', label: 'New', icon: 'open' },
  { view: 'acknowledged', label: 'Acknowledged', icon: 'acknowledged' },
  { view: 'cleared', label: 'Cleared', icon: 'cleared' },
] as const;

/** The sidebar: alarm views with counts, every plant with its worst alarm and data health, who is on shift. */
export function Nav(props: Props) {
  const { plants, answeredAt, incidents, view, plant: chosen, folded, handlers, onView, onPlant } = props;
  const now = useNow();
  const active = incidents.filter((i) => isSectionKey(i.status));
  return (
    <nav className={`${styles.nav} ${folded ? styles.folded : ''}`} aria-label="Console">
      <NavItem icon="search" label="Search" shortcut={shortcuts.palette.keys} onClick={handlers.palette} />
      <NavItem
        icon="overview"
        label="Overview"
        shortcut={shortcuts.goOverview.keys}
        onClick={handlers.goOverview}
      />
      <h2 className={styles.heading}>Alarms</h2>
      {VIEWS.map(({ view: target, label, icon }) => {
        const count = target === null ? active.length : active.filter((i) => i.status === target).length;
        return (
          <NavItem
            key={label}
            icon={icon}
            label={label}
            current={chosen === null && view === target}
            onClick={() => onView(target)}
          >
            <span className={styles.count}>{count}</span>
          </NavItem>
        );
      })}
      <h2 className={styles.heading}>Plants</h2>
      <ul className={styles.plants}>
        {plants.map((plant) => {
          const going = active.filter((i) => i.plant === plant.id && i.status !== 'cleared');
          const worst = going.find((i) => i.severity === 'high') ?? going[0];
          const stale = plantFreshness(plant, answeredAt, now).kind === 'stale';
          return (
            <li key={plant.id}>
              <NavItem
                icon="plant"
                label={plant.id}
                current={chosen === plant.id}
                onClick={() => onPlant(plant.id)}
              >
                {stale ? <AlarmGlyph alarm="stale" /> : null}
                {worst ? (
                  <>
                    <AlarmGlyph alarm={alarmKey(worst.severity)} />
                    <span className={styles.count}>{going.length}</span>
                  </>
                ) : null}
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

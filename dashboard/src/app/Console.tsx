import { useNavigate, useSearch } from '@tanstack/react-router';
import { useRef, useState } from 'react';
import { useAcknowledge } from '@/api/actions';
import { AlertFeed } from '@/features/alerts-feed/AlertFeed';
import { useFeed } from '@/features/alerts-feed/useFeed';
import { IncidentPanel } from '@/features/incident/IncidentPanel';
import { CommandPalette, type PaletteItem } from '@/features/palette/CommandPalette';
import { KeyboardHelp } from '@/features/palette/KeyboardHelp';
import { PlantsPanel } from '@/features/plants/PlantsPanel';
import type { components } from '@/gen/alerts-api';
import { moveSelection, nextNew, rowIncident, type SectionKey } from '@/lib/feed';
import { processName, topTag } from '@/lib/incidents';
import { setPreferences } from '@/lib/preferences';
import { type Command, shortcuts } from '@/lib/shortcuts';
import { usePreferences } from '@/ui/usePreferences';
import { useWideViewport } from '@/ui/useWideViewport';
import { Announcer } from './Announcer';
import styles from './Console.module.css';
import { useKeymap } from './keymap';
import { Nav } from './Nav';
import { OperatorField } from './OperatorField';
import { PaneBoundary } from './PaneBoundary';

type Incident = components['schemas']['Incident'];

/** What the URL holds: the selected alarm and what the feed is narrowed to. */
export type Search = { incident?: string; q?: string; view?: SectionKey; plant?: string };

/** The operator's screen: alarms on the left, always; the selected one in the middle. */
export function Console() {
  const {
    incident: selected = null,
    q: filter = '',
    view = null,
    plant = null,
  } = useSearch({ strict: false });
  const navigate = useNavigate({ from: '/' });
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [overlay, setOverlay] = useState<'palette' | 'help' | null>(null);
  const [askingName, setAskingName] = useState(false);
  const waiting = useRef<Incident | null>(null);
  const filterInput = useRef<HTMLInputElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { operator, sidebar } = usePreferences();
  const wide = useWideViewport();
  const folded = sidebar === 'folded' || (sidebar === 'auto' && !wide);
  const acknowledge = useAcknowledge();
  const feed = useFeed({ view, plant, filter, selected, expanded });
  const { rows, incidents, plants, clocks, tags } = feed;
  const incident = incidents.find((i) => i.id === selected);

  const select = (id: string | null) =>
    navigate({
      search: ({ incident: _, ...rest }: Search) => (id === null ? rest : { ...rest, incident: id }),
      replace: true,
    });
  const setPlace = (place: Pick<Search, 'view' | 'plant'>) =>
    navigate({
      search: ({ incident: at }: Search) => ({ ...(at === undefined ? {} : { incident: at }), ...place }),
    });
  const setFilter = (q: string) =>
    navigate({ search: ({ q: _, ...rest }: Search) => (q === '' ? rest : { ...rest, q }), replace: true });
  const toggleGroup = (key: string) =>
    setExpanded((keys) =>
      keys.has(key) ? new Set([...keys].filter((k) => k !== key)) : new Set([...keys, key]),
    );
  const ack = (target: Incident | undefined) => {
    if (target?.status !== 'open') return;
    if (operator !== '') return acknowledge.mutate({ incident: target, operator });
    waiting.current = target;
    setAskingName(true);
  };
  const open = () => {
    const group = rows.find((row) => row.type === 'group' && rowIncident(row)?.id === selected);
    if (group) toggleGroup(group.key);
    else heading.current?.focus();
  };

  const handlers: Record<Command, () => void> = {
    next: () => select(moveSelection(rows, selected, 1)),
    previous: () => select(moveSelection(rows, selected, -1)),
    nextNew: () => select(nextNew(rows, selected) ?? selected),
    open,
    close: () => (document.activeElement === heading.current ? heading.current?.blur() : select(null)),
    acknowledge: () => ack(incident),
    filter: () => filterInput.current?.focus(),
    goAlarms: () => setPlace({}),
    goOverview: () => select(null),
    sidebar: () => setPreferences({ sidebar: folded ? 'open' : 'folded' }),
    palette: () => setOverlay('palette'),
    theme: () =>
      setPreferences({
        theme: getComputedStyle(document.documentElement).colorScheme === 'dark' ? 'light' : 'dark',
      }),
    help: () => setOverlay('help'),
  };
  useKeymap(handlers);

  const items = (): PaletteItem[] => [
    ...(Object.keys(shortcuts) as Command[])
      .filter(
        (command) => command !== 'palette' && (command !== 'acknowledge' || incident?.status === 'open'),
      )
      .map((command) => ({
        id: command,
        group: 'Actions' as const,
        label: shortcuts[command].label,
        keys: shortcuts[command].keys,
        run: handlers[command],
      })),
    ...incidents.map((i) => ({
      id: i.id,
      group: 'Alarms' as const,
      label: `${topTag(i) ?? 'No tag'} ${tags.get(i.plant)?.get(topTag(i) ?? '')?.description ?? ''}`,
      detail: `${i.plant} · ${processName(topTag(i))} · ${i.status === 'open' ? 'new' : i.status}`,
      run: () => select(i.id),
    })),
    ...(plants.data ?? []).map(({ id }) => ({
      id,
      group: 'Plants' as const,
      label: id,
      detail: 'Show its alarms',
      run: () => setPlace({ plant: id }),
    })),
  ];
  const newCount = incidents.filter((i) => i.status === 'open').length;

  return (
    <div className={`${styles.console} ${folded ? '' : styles.unfolded}`}>
      <title>{newCount > 0 ? `(${newCount}) Alarms` : 'Alarms'}</title>
      <Nav
        plants={plants.data ?? []}
        answeredAt={plants.dataUpdatedAt}
        incidents={incidents}
        view={view}
        plant={plant}
        folded={folded}
        handlers={handlers}
        onView={(next) => setPlace(next === null ? {} : { view: next })}
        onPlant={(id) => setPlace({ plant: id })}
      >
        <OperatorField
          operator={operator}
          folded={folded}
          open={askingName}
          onOpenChange={setAskingName}
          onSaved={(name) => {
            if (waiting.current) acknowledge.mutate({ incident: waiting.current, operator: name });
            waiting.current = null;
          }}
        />
      </Nav>
      <main className={styles.panes}>
        <h1 className="visually-hidden">Operator console</h1>
        <PaneBoundary name="Alarms">
          <AlertFeed
            feed={feed}
            view={view}
            filter={filter}
            filterInput={filterInput}
            selected={selected}
            onFilter={setFilter}
            onShowAll={handlers.goAlarms}
            onSelect={select}
            onToggleGroup={toggleGroup}
          />
        </PaneBoundary>
        <PaneBoundary name="Incident" key={incident?.id}>
          {incident ? (
            <IncidentPanel
              incident={incident}
              tags={tags.get(incident.plant)}
              now={clocks.get(incident.plant) ?? null}
              headingRef={heading}
              onAcknowledge={() => ack(incident)}
            />
          ) : (
            <PlantsPanel plants={plants} incidents={incidents} />
          )}
        </PaneBoundary>
      </main>
      <Announcer incidents={incidents} />
      {overlay === 'palette' ? <CommandPalette items={items()} onClose={() => setOverlay(null)} /> : null}
      {overlay === 'help' ? <KeyboardHelp onClose={() => setOverlay(null)} /> : null}
    </div>
  );
}

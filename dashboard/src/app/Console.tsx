import { useQuery } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { incidentQuery } from '@/api/incidents';
import { AlertFeed } from '@/features/alerts-feed/AlertFeed';
import { useFeed } from '@/features/alerts-feed/useFeed';
import { IncidentPane } from '@/features/incident/IncidentPane';
import { CommandPalette } from '@/features/palette/CommandPalette';
import { KeyboardHelp } from '@/features/palette/KeyboardHelp';
import { PlantsPanel } from '@/features/plants/PlantsPanel';
import { type FeedRow, moveSelection, nextNew, rowIncident } from '@/lib/feed';
import { setPreferences } from '@/lib/preferences';
import type { Command } from '@/lib/shortcuts';
import { usePreferences } from '@/ui/usePreferences';
import { useWideViewport } from '@/ui/useWideViewport';
import { Announcer } from './Announcer';
import styles from './Console.module.css';
import { useKeymap } from './keymap';
import { Nav } from './Nav';
import { OperatorField } from './OperatorField';
import { PaneBoundary } from './PaneBoundary';
import { paletteItems } from './paletteItems';
import { useAckFlow } from './useAckFlow';
import { usePlace } from './usePlace';

/** The operator's screen: alarms on the left, always; the selected one in the middle. */
export function Console() {
  const { selected, filter, view, plant, select, narrow, setFilter } = usePlace();
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const [overlay, setOverlay] = useState<'palette' | 'help' | null>(null);
  const returnTo = useRef<Element | null>(null);
  const filterInput = useRef<HTMLInputElement>(null);
  const followFocus = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const { operator, sidebar } = usePreferences();
  const wide = useWideViewport();
  const folded = sidebar === 'folded' || (sidebar === 'auto' && !wide);
  const { ack, askingName, onNameOpenChange, onNameSaved } = useAckFlow(operator);
  const feed = useFeed({ view, plant, filter, selected, expanded });
  const { rows, incidents, plants, stalePlants, clocks, tags } = feed;
  // Resolved incidents, and any the list has not brought yet, are known from their own address only.
  const own = useQuery({ ...incidentQuery(selected ?? ''), enabled: selected !== null });
  const incident = incidents?.find((i) => i.id === selected) ?? own.data;

  const move = (id: string | null) => {
    if (id === null || id === selected) return;
    followFocus.current = true;
    select(id);
  };
  const toggleGroup = ({
    key,
    expanded: isOpen,
    incidents: members,
  }: Extract<FeedRow, { type: 'group' }>) => {
    setExpanded((keys) => (isOpen ? new Set([...keys].filter((k) => k !== key)) : new Set([...keys, key])));
    // The selection keeps its group open, so closing the group hands it to the first alarm, which stands for it.
    const first = members[0];
    if (isOpen && first && members.some((i) => i.id === selected)) select(first.id);
  };
  const show = (next: 'palette' | 'help') => {
    returnTo.current = document.activeElement;
    setOverlay(next);
  };
  const overlayProps = {
    onClose: () => setOverlay(null),
    returnFocus: () => {
      if (returnTo.current instanceof HTMLElement) returnTo.current.focus({ preventScroll: true });
    },
  };
  const open = () => {
    const group = rows.find((row) => row.type === 'group' && rowIncident(row)?.id === selected);
    if (group?.type === 'group') toggleGroup(group);
    else heading.current?.focus();
  };

  const handlers: Record<Command, () => void> = {
    next: () => move(moveSelection(rows, selected, 1)),
    previous: () => move(moveSelection(rows, selected, -1)),
    nextNew: () => move(nextNew(rows, selected)),
    open,
    close: () => (document.activeElement === heading.current ? heading.current?.blur() : select(null)),
    acknowledge: () => ack(incident),
    filter: () => filterInput.current?.focus(),
    goAlarms: () => narrow({}),
    goOverview: () => select(null),
    sidebar: () => setPreferences({ sidebar: folded ? 'open' : 'folded' }),
    palette: () => show('palette'),
    theme: () =>
      setPreferences({
        theme: getComputedStyle(document.documentElement).colorScheme === 'dark' ? 'light' : 'dark',
      }),
    help: () => show('help'),
  };
  useKeymap(handlers);

  const items = () =>
    paletteItems({
      handlers,
      canAcknowledge: incident?.status === 'open',
      incidents: incidents ?? [],
      plants: plants.data ?? [],
      tags,
      onSelect: select,
      onView: (next) => narrow({ view: next }),
      onPlant: (id) => narrow({ plant: id }),
      onSetName: () => onNameOpenChange(true),
    });
  const newCount = incidents?.filter((i) => i.status === 'open').length;

  return (
    <div className={`${styles.console} ${folded ? '' : styles.unfolded}`}>
      <title>
        {newCount === undefined ? 'Alarms: not loaded' : newCount > 0 ? `(${newCount}) Alarms` : 'Alarms'}
      </title>
      <Nav
        plants={plants}
        stalePlants={stalePlants}
        moreCleared={feed.moreCleared}
        incidents={incidents}
        view={view}
        plant={plant}
        folded={folded}
        handlers={handlers}
        onView={(next) => narrow(next === null ? {} : { view: next })}
        onPlant={(id) => narrow({ plant: id })}
      >
        <OperatorField
          operator={operator}
          folded={folded}
          open={askingName}
          onOpenChange={onNameOpenChange}
          onSaved={onNameSaved}
        />
      </Nav>
      <main className={styles.panes}>
        <h1 className="visually-hidden">Operator console</h1>
        <PaneBoundary name="Alarms">
          <AlertFeed
            feed={feed}
            view={view}
            plant={plant}
            filter={filter}
            filterInput={filterInput}
            selected={selected}
            onFilter={setFilter}
            onShowAll={handlers.goAlarms}
            followFocus={followFocus}
            onSelect={(id) => (id === selected ? heading.current?.focus() : select(id))}
            onToggleGroup={toggleGroup}
          />
        </PaneBoundary>
        <PaneBoundary name="Incident" key={selected}>
          {selected !== null ? (
            <IncidentPane
              incident={incident}
              query={own}
              tags={tags}
              clocks={clocks}
              stalePlants={stalePlants}
              headingRef={heading}
              onAcknowledge={() => ack(incident)}
            />
          ) : (
            <PlantsPanel plants={plants} incidents={incidents} />
          )}
        </PaneBoundary>
      </main>
      <Announcer incidents={incidents} />
      {overlay === 'palette' ? <CommandPalette items={items()} {...overlayProps} /> : null}
      {overlay === 'help' ? <KeyboardHelp {...overlayProps} /> : null}
    </div>
  );
}

import { useQuery } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { usePendingActions, withPending } from '@/api/actions';
import { incidentQuery } from '@/api/incidents';
import { AlertFeed } from '@/features/alerts-feed/AlertFeed';
import { useFeed } from '@/features/alerts-feed/useFeed';
import { CommandPalette } from '@/features/palette/CommandPalette';
import { KeyboardHelp } from '@/features/palette/KeyboardHelp';
import { PlantsPanel } from '@/features/plants/PlantsPanel';
import type { FeedRow } from '@/lib/feed';
import { PaneBoundary } from '@/ui/PaneBoundary';
import { usePreferences } from '@/ui/usePreferences';
import { useWideViewport } from '@/ui/useWideViewport';
import { Announcer } from './Announcer';
import styles from './Console.module.css';
import { commands, unavailableCommands } from './commands';
import { Detail } from './Detail';
import { useKeymap } from './keymap';
import { Nav } from './Nav';
import { OperatorField } from './OperatorField';
import { paletteItems } from './paletteItems';
import { useOverlay } from './useOverlay';
import { usePlace } from './usePlace';
import { usePopup } from './usePopup';
import { useRecord } from './useRecord';
import { useSelection } from './useSelection';

/** The operator's screen: alarms on the left, always; the selected one in the middle. */
export function Console() {
  const { selected, filter, view, plant, select, narrow, setFilter } = usePlace();
  const [expanded, setExpanded] = useState<ReadonlySet<string>>(new Set());
  const { overlay, show, overlayProps } = useOverlay();
  const filterInput = useRef<HTMLInputElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const { operator, sidebar } = usePreferences();
  const wide = useWideViewport();
  const folded = sidebar === 'folded' || (sidebar === 'auto' && !wide);
  const { record, askingName, onNameOpenChange, onNameSaved } = useRecord(operator);
  const copilot = useRef<HTMLHeadingElement>(null);
  const trend = useRef<HTMLHeadingElement>(null);
  const headings = { incident: heading, trend, copilot };
  const feed = useFeed({ view, plant, filter, selected, expanded });
  const { rows, incidents, plants, stalePlants, tags } = feed;
  const pending = usePendingActions();
  // Resolved incidents, and any the list has not brought yet, are known from their own address only.
  const own = useQuery({ ...incidentQuery(selected ?? ''), enabled: selected !== null });
  const incident = incidents?.find((i) => i.id === selected) ?? (own.data && withPending(own.data, pending));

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
  const { followFocus, step, toNextNew, selectedGroup } = useSelection({ rows, selected, select });
  const unavailable = unavailableCommands(incident);
  const { popup, setPopup } = usePopup(incident, unavailable);
  const handlers = commands({
    incident,
    unavailable,
    folded,
    headings,
    filterInput,
    step,
    toNextNew,
    onOpen: () => {
      const group = selectedGroup();
      if (group) toggleGroup(group);
      else heading.current?.focus();
    },
    onDeselect: () => select(null),
    onShowAll: () => narrow({}),
    onRecord: record,
    onPopup: setPopup,
    onOverlay: show,
  });
  useKeymap(handlers);

  const items = () =>
    paletteItems({
      handlers,
      unavailable,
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
        {selected === null ? (
          <div className={styles.overview}>
            <PaneBoundary name="Plants">
              <PlantsPanel plants={plants} incidents={incidents} />
            </PaneBoundary>
          </div>
        ) : (
          <Detail
            incident={incident}
            query={own}
            feed={feed}
            operator={operator}
            popup={popup}
            headings={headings}
            onPopup={setPopup}
            onRecord={record}
            onSelect={select}
          />
        )}
      </main>
      <Announcer incidents={incidents} />
      {overlay === 'palette' ? <CommandPalette items={items()} {...overlayProps} /> : null}
      {overlay === 'help' ? <KeyboardHelp {...overlayProps} /> : null}
    </div>
  );
}

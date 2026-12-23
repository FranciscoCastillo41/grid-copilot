import { useQuery } from '@tanstack/react-query';
import { useRef, useState } from 'react';
import { usePendingActions, withPending } from '@/api/actions';
import { incidentQuery } from '@/api/incidents';
import { streamQuery } from '@/api/stream';
import { AlertFeed } from '@/features/alerts-feed/AlertFeed';
import { useFeed } from '@/features/alerts-feed/useFeed';
import { CommandPalette } from '@/features/palette/CommandPalette';
import { KeyboardHelp } from '@/features/palette/KeyboardHelp';
import type { TrendMover } from '@/features/tag/TagTrend';
import type { FeedRow } from '@/lib/feed';
import { topTag } from '@/lib/incidents';
import { PaneBoundary } from '@/ui/PaneBoundary';
import { usePreferences } from '@/ui/usePreferences';
import { useWideViewport } from '@/ui/useWideViewport';
import { Announcer } from './Announcer';
import styles from './Console.module.css';
import { commands, unavailableCommands } from './commands';
import { Detail } from './Detail';
import { diagramTarget } from './diagramTarget';
import { useKeymap } from './keymap';
import { Middle } from './Middle';
import { Nav } from './Nav';
import { OperatorField } from './OperatorField';
import { paletteItems } from './paletteItems';
import { useOverlay } from './useOverlay';
import { usePlace } from './usePlace';
import { usePopup } from './usePopup';
import { useRecord } from './useRecord';
import { useSelection } from './useSelection';

/** What the browser tab says: it is often all of the console that shows. */
function tabTitle(newCount: number | undefined, stale: boolean): string {
  if (newCount === undefined) return 'Alarms: not loaded';
  return `${stale ? 'STALE ' : ''}${newCount > 0 ? `(${newCount}) ` : ''}Alarms`;
}

/** The operator's screen: alarms on the left, always; the selected one in the middle. */
export function Console() {
  const place = usePlace();
  const { selected, filter, view, plant, tag, select, narrow, setFilter, openTag, closeTag } = place;
  const { front, openDiagram } = place;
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
  const mover = useRef<TrendMover>(null);
  const focusOn = useRef<string | null>(null);
  const headings = { incident: heading, trend, copilot };
  const feed = useFeed({ view, plant, filter, selected, expanded });
  const { rows, incidents, plants, stalePlants, tags } = feed;
  const { data: stream } = useQuery(streamQuery);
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
  const { followFocus, step, toNextNew, selectedGroup } = useSelection({
    rows,
    selected,
    behind: front,
    select,
  });
  // Behind a tag or a diagram the alarm is out of sight: nothing may be recorded about it from there.
  const inSight = front ? undefined : incident;
  const target = diagramTarget({ place, incident, firstPlant: plant ?? plants.data?.[0]?.id });
  const unavailable = unavailableCommands(inSight, tag !== null, target !== null);
  const showDiagram = () => target && openDiagram(target.plant, target.process);
  const closeFront = () => (tag ? closeTag() : front ? place.closeFront() : select(null));
  const { popup, setPopup } = usePopup(inSight, unavailable);
  const handlers = commands({
    incident: inSight,
    unavailable,
    folded,
    headings,
    filterInput,
    step,
    toNextNew,
    onOpen: () => {
      const group = selectedGroup();
      if (front) closeFront();
      else if (group) toggleGroup(group);
      else heading.current?.focus();
    },
    onTopTag: () => {
      const top = inSight && topTag(inSight);
      if (top) openTag(inSight.plant, top);
    },
    onDiagram: showDiagram,
    onMove: (direction) => mover.current?.move(direction),
    onWindow: (to) => tag && place.setWindow({ ...place.window, ...to }),
    onClose: closeFront,
    onDeselect: () => select(null),
    onHandover: () => place.openHandover(place.handover ?? '8h'),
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
      onTag: openTag,
      onDiagram: openDiagram,
      onSetName: () => onNameOpenChange(true),
    });
  const newCount = incidents?.filter((i) => i.status === 'open').length;

  return (
    <div className={`${styles.console} ${folded ? '' : styles.unfolded}`}>
      <title>{tabTitle(newCount, stream?.kind === 'down')}</title>
      <Nav
        plants={plants}
        stalePlants={stalePlants}
        moreCleared={feed.moreCleared}
        incidents={incidents}
        view={view}
        plant={plant}
        handover={place.handover !== null}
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
            onSelect={(id) => (id === selected && !front ? heading.current?.focus() : select(id))}
            onToggleGroup={toggleGroup}
          />
        </PaneBoundary>
        <Middle
          place={place}
          feed={feed}
          operator={operator}
          mover={mover}
          onDiagram={showDiagram}
          onSelect={(id) => {
            focusOn.current = id;
            select(id);
          }}
        >
          <Detail
            incident={incident}
            query={own}
            feed={feed}
            operator={operator}
            popup={popup}
            headings={headings}
            focusOn={focusOn}
            onPopup={setPopup}
            onRecord={record}
            onSelect={select}
            onOpenTag={openTag}
            onOpenDiagram={showDiagram}
          />
        </Middle>
      </main>
      <Announcer incidents={incidents} times={feed.times} />
      {overlay === 'palette' ? <CommandPalette items={items()} {...overlayProps} /> : null}
      {overlay === 'help' ? <KeyboardHelp {...overlayProps} /> : null}
    </div>
  );
}

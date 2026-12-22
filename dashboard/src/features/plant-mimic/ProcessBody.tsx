import type { components } from '@/gen/alerts-api';
import type { AlarmKey, ProcessKey } from '@/lib/incidents';
import { places } from './boiler';
import { Instrument } from './Instrument';
import { Mimic } from './Mimic';
import { ProcessTable } from './ProcessTable';

type Tag = components['schemas']['Tag'];
type Props = {
  process: ProcessKey;
  tags: readonly Tag[];
  readings: ReadonlyMap<string, number>;
  alarms: ReadonlyMap<string, AlarmKey>;
  onOpen: (tag: string) => void;
};

const drawn = new Set(places.map(({ tag }) => tag));

/** The boiler as a diagram, and every tag that is not on one as a table. */
export function ProcessBody({ process, tags, readings, alarms, onOpen }: Props) {
  if (process !== 'P1') {
    return (
      <ProcessTable
        heading="The dataset has no piping map of this process, so its tags are listed"
        tags={tags}
        readings={readings}
        alarms={alarms}
        onOpen={onOpen}
      />
    );
  }
  const instrument = (name: string) => {
    const known = tags.find(({ tag }) => tag === name);
    return known ? (
      <Instrument
        known={known}
        value={readings.get(name)}
        alarm={alarms.get(name)}
        onOpen={() => onOpen(name)}
      />
    ) : null;
  };
  const rest = tags.filter(({ tag }) => !drawn.has(tag));
  return (
    <>
      <Mimic instrument={instrument} />
      {rest.length > 0 ? (
        <ProcessTable
          heading="Setpoints, commands and the rest"
          tags={rest}
          readings={readings}
          alarms={alarms}
          onOpen={onOpen}
        />
      ) : null}
    </>
  );
}

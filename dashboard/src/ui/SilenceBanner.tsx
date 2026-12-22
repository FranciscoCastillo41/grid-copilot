import type { Silence } from '@/lib/freshness';
import { timeIn } from '@/lib/time';
import { usePlantTime } from './plantTime';
import { StaleBanner } from './StaleBanner';

type Props = {
  silence: Silence;
  plant: string;
  /** What stands still when this console hears nothing, as in "This incident". */
  what: string;
};

/** Why what is below may be out of date: the plant sends nothing, or this console hears nothing. */
export function SilenceBanner({ silence, plant, what }: Props) {
  const time = usePlantTime();
  if (silence.kind === 'console') {
    const own = timeIn(null);
    return (
      <StaleBanner
        what={`${what} is not updating`}
        detail={`Since ${own.clock(silence.since)}, ${own.whose}.`}
      />
    );
  }
  return (
    <StaleBanner
      what={`No data from ${plant}`}
      detail={
        silence.since === null
          ? 'None has arrived yet.'
          : `Since ${time.dateTime(silence.since)}, ${time.whose || 'plant time'}.`
      }
    />
  );
}

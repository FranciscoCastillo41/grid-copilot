import type { Silence } from '@/lib/freshness';
import { formatClock, formatDateTime } from '@/lib/time';
import { StaleBanner } from './StaleBanner';

type Props = {
  silence: Silence;
  plant: string;
  /** What stands still when this console hears nothing, as in "This incident". */
  what: string;
};

/** Why what is below may be out of date: the plant sends nothing, or this console hears nothing. */
export function SilenceBanner({ silence, plant, what }: Props) {
  if (silence.kind === 'console') {
    return <StaleBanner what={`${what} is not updating`} detail={`Since ${formatClock(silence.since)}.`} />;
  }
  return (
    <StaleBanner
      what={`No data from ${plant}`}
      detail={
        silence.since === null
          ? 'None has arrived yet.'
          : `Since ${formatDateTime(silence.since)}, plant time.`
      }
    />
  );
}

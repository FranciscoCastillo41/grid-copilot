import { useQuery } from '@tanstack/react-query';
import { streamQuery } from '@/api/stream';
import { timeIn } from '@/lib/time';
import { StaleBanner } from '@/ui/StaleBanner';
import { useNow } from '@/ui/useNow';

/** Says so the moment live alarms stop arriving. Silence must never look like calm. */
export function FeedStatus() {
  const { data: stream } = useQuery(streamQuery);
  const now = useNow();
  if (stream?.kind !== 'down') return null;
  const own = timeIn(null);
  const seconds = Math.max(0, Math.ceil((stream.retryAt - now) / 1000));
  return (
    <StaleBanner
      what="New alarms are not arriving"
      detail={`Since ${own.clock(stream.since)}, ${own.whose}. ${seconds > 0 ? `Retrying in ${seconds} s` : 'Retrying now'}.`}
    />
  );
}

import { SHIFT_LABELS, type ShiftKey } from '@/lib/handover';
import { timeIn } from '@/lib/time';
import { DetailPane } from '@/ui/DetailPane';
import { Failure } from '@/ui/Failure';
import { Segments } from '@/ui/Segments';
import { Skeleton } from '@/ui/Skeleton';
import { StaleBanner } from '@/ui/StaleBanner';
import styles from './Handover.module.css';
import { HandoverSection } from './HandoverSection';
import { Outgoing } from './Outgoing';
import { type HandoverSource, useHandover } from './useHandover';

type Props = {
  shift: ShiftKey;
  source: HandoverSource;
  /** Why the alarms could not be read, if so. */
  error: unknown;
  onRetry: () => void;
  operator: string;
  back: string;
  onShift: (shift: ShiftKey) => void;
  onSelect: (incident: string) => void;
  onClose: () => void;
};

const OPTIONS = Object.entries(SHIFT_LABELS).map(([key, label]) => ({ key: key as ShiftKey, label }));

/** What the next shift needs to know, written from the incident log. The outgoing operator adds to it (3.3). */
export function HandoverView({ shift, source, error, onRetry, operator, back, ...on }: Props) {
  const { sections, readAgain } = useHandover(shift, source);
  const failed = error ?? source.plants.error;
  const own = timeIn(null);
  const { deafSince } = source;
  return (
    <DetailPane
      label="Shift handover"
      title="Shift handover"
      meta={`Everything still open, and what ended in the last ${SHIFT_LABELS[shift]} on each plant’s own clock`}
      warning={
        deafSince === null ? null : (
          <StaleBanner
            what="This handover is not updating"
            detail={`Since ${own.clock(deafSince)}, ${own.whose}.`}
          />
        )
      }
      back={back}
      onClose={on.onClose}
    >
      <div className={styles.onScreen}>
        <Segments legend="Length of the shift" options={OPTIONS} chosen={shift} onChoose={on.onShift} />
      </div>
      {sections !== null ? (
        <>
          {sections.map((section) => (
            <HandoverSection key={section.title} {...section} onSelect={on.onSelect} onRetry={readAgain} />
          ))}
          <Outgoing sections={sections} operator={operator} />
        </>
      ) : failed ? (
        <Failure title="The handover could not be written" error={failed} onRetry={onRetry} />
      ) : (
        <Skeleton rows={8} label="Loading handover" />
      )}
    </DetailPane>
  );
}

import type { components } from '@/gen/alerts-api';
import { foundAgainstExpected } from '@/lib/describe';
import { usePlantTime } from '@/ui/plantTime';
import styles from './FailedChecks.module.css';

type Schemas = components['schemas'];
type Props = {
  checks: NonNullable<Schemas['Evidence']['checks']>;
  /** The second the readings were taken, plant time. */
  at: number;
  tags: ReadonlyMap<string, Schemas['Tag']> | undefined;
};

/** What does not add up in the plant, worst first: the reason this alarm exists, in words. */
export function FailedChecks({ checks, at, tags }: Props) {
  const time = usePlantTime();
  return (
    <ul className={styles.list}>
      {checks.map((check) => (
        <li key={check.check}>
          <span className={styles.meaning}>{check.meaning}.</span>
          <span className={styles.found}>
            At {time.clock(at)}, {foundAgainstExpected(check, tags?.get(check.tag)?.unit)}.
          </span>
        </li>
      ))}
    </ul>
  );
}

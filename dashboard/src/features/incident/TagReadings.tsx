import type { components } from '@/gen/alerts-api';
import { deviation } from '@/lib/describe';
import { formatSigma, formatValue } from '@/lib/format';
import { LinkButton } from '@/ui/LinkButton';
import { usePlantTime } from '@/ui/plantTime';
import { ValueBar } from '@/ui/ValueBar';
import styles from './TagReadings.module.css';

type Schemas = components['schemas'];
type Reading = NonNullable<Schemas['Evidence']['top_tags']>[number];
type Checks = NonNullable<Schemas['Evidence']['checks']>;
type Props = {
  readings: readonly Reading[];
  /** The control checks that failed; empty for a detector that has none. */
  checks: Checks;
  /** The second they were taken, plant time. */
  at: number;
  tags: ReadonlyMap<string, Schemas['Tag']> | undefined;
  /** Opens the tag's own view. */
  onOpen: (tag: string) => void;
};

/** Why a tag that is inside its normal band is on the list. */
function whyListed(tag: string, checks: Checks): string {
  if (checks.length === 0) return 'In its normal band, but out of step with the other sensors';
  return checks.some((check) => check.tag === tag)
    ? 'In its normal band, but not as expected'
    : 'In its normal band, used by a failed check';
}

/** The tags that stand out or that the failed checks compare, each against its own normal band. */
export function TagReadings({ readings, checks, at, tags, onOpen }: Props) {
  const time = usePlantTime();
  return (
    <table className={styles.table}>
      <thead>
        <tr>
          <th scope="col">Tag</th>
          <th scope="col" className={styles.number}>
            Reading at {time.clock(at)}
          </th>
          <th scope="col">Against normal</th>
          <th scope="col" className={styles.number}>
            Off by
          </th>
        </tr>
      </thead>
      <tbody>
        {readings.map((reading) => {
          const tag = tags?.get(reading.tag);
          const unit = tag?.unit ? ` ${tag.unit}` : '';
          const place = deviation(reading);
          return (
            <tr key={reading.tag}>
              <th scope="row">
                <LinkButton mono onClick={() => onOpen(reading.tag)}>
                  {reading.tag}
                </LinkButton>
                <span className={styles.meaning}>{tag?.description ?? 'No description'}</span>
              </th>
              {place === null ? (
                <td colSpan={3} className={styles.note}>
                  This alarm carries no reading for the tag.
                </td>
              ) : (
                <>
                  <td className={styles.number}>
                    {formatValue(place.value)}
                    {unit}
                  </td>
                  <td>
                    <ValueBar
                      value={place.value}
                      low={place.low}
                      high={place.high}
                      label={`${formatValue(place.value)}${unit}; normal ${formatValue(place.low)} to ${formatValue(place.high)}${unit}`}
                    />
                    <span className={styles.note}>
                      {place.inBand
                        ? whyListed(reading.tag, checks)
                        : `Normal ${formatValue(place.low)} to ${formatValue(place.high)}${unit}`}
                    </span>
                  </td>
                  <td className={styles.number}>{formatSigma(place.sigmas)}</td>
                </>
              )}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

import type { ReactNode } from 'react';
import type { components } from '@/gen/alerts-api';
import { deviation } from '@/lib/describe';
import { formatReading, formatSigma } from '@/lib/format';
import type { AlarmKey } from '@/lib/incidents';
import { AlarmGlyph } from '@/ui/AlarmGlyph';
import { LinkButton } from '@/ui/LinkButton';
import { ValueBar } from '@/ui/ValueBar';
import styles from './ProcessTable.module.css';

type Props = {
  heading: ReactNode;
  tags: readonly components['schemas']['Tag'][];
  readings: ReadonlyMap<string, number>;
  alarms: ReadonlyMap<string, AlarmKey>;
  onOpen: (tag: string) => void;
};

/** Tags with no place on a diagram, each with its reading against normal. */
export function ProcessTable({ heading, tags, readings, alarms, onOpen }: Props) {
  return (
    <section>
      <h3 className={styles.heading}>{heading}</h3>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col">Tag</th>
            <th scope="col" className={styles.number}>
              Reading
            </th>
            <th scope="col">Against normal</th>
            <th scope="col" className={styles.number}>
              Off by
            </th>
          </tr>
        </thead>
        <tbody>
          {tags.map((tag) => {
            const value = readings.get(tag.tag);
            const place = deviation({ ...tag, value });
            const alarm = alarms.get(tag.tag);
            return (
              <tr key={tag.tag}>
                <th scope="row">
                  <LinkButton mono onClick={() => onOpen(tag.tag)}>
                    {tag.tag}
                  </LinkButton>{' '}
                  {alarm ? <AlarmGlyph alarm={alarm} /> : null}{' '}
                  <span className={styles.meaning}>{tag.description ?? 'No description'}</span>
                </th>
                <td className={styles.number}>
                  {value === undefined ? 'No reading' : formatReading(value, tag.unit)}
                </td>
                <td>
                  {place ? (
                    <ValueBar
                      value={place.value}
                      low={place.low}
                      high={place.high}
                      label={`Normal ${formatReading(place.low, null)} to ${formatReading(place.high, tag.unit)}`}
                    />
                  ) : (
                    <span className={styles.none}>{value === undefined ? '' : 'No normal range'}</span>
                  )}
                </td>
                <td className={styles.number}>{place ? formatSigma(place.sigmas) : ''}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

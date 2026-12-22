import type { CSSProperties, ReactNode } from 'react';
import { HEIGHT, type Pipe, type Place, pipes, places, pumps, valves, vessels, WIDTH } from './boiler';
import styles from './Mimic.module.css';

type Props = {
  /** Draws the instrument that stands at a place; null when the plant does not send it. */
  instrument: (tag: string) => ReactNode;
};

const points = (pipe: Pipe) => pipe.map((point) => point.join(',')).join(' ');

/** The boiler as flat equipment and pipes, with each instrument's reading beside it (DESIGN.md 8.5). */
export function Mimic({ instrument }: Props) {
  const shown = places
    .map((place): Place & { content: ReactNode } => ({ ...place, content: instrument(place.tag) }))
    .filter(({ content }) => content !== null);
  return (
    <div className={styles.scroller} style={{ '--columns': WIDTH, '--rows': HEIGHT } as CSSProperties}>
      <div className={styles.mimic}>
        <svg className={styles.drawing} viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
          <marker
            id="flow"
            viewBox="0 0 2 2"
            refX="2"
            refY="1"
            markerWidth="1.75"
            markerHeight="1.75"
            markerUnits="userSpaceOnUse"
            orient="auto"
          >
            <path className={styles.arrow} d="M0 0 2 1 0 2Z" />
          </marker>
          {pipes.map((pipe) => (
            <polyline
              key={points(pipe)}
              className={styles.pipe}
              points={points(pipe)}
              markerEnd="url(#flow)"
            />
          ))}
          {shown.map(({ tag, tap }) =>
            tap ? <polyline key={tag} className={styles.tap} points={points(tap)} /> : null,
          )}
          {vessels.map(({ name, ...box }) => (
            <rect key={name} className={styles.equipment} {...box} />
          ))}
          {pumps.map(([x, y]) => (
            <g key={`${x} ${y}`} className={styles.equipment}>
              <circle cx={x} cy={y} r="1.75" />
              <path d={`M${x - 0.75} ${y - 1} ${x + 1} ${y} ${x - 0.75} ${y + 1}Z`} />
            </g>
          ))}
          {valves.map(({ at: [x, y], upright }) => (
            <path
              key={`${x} ${y}`}
              className={styles.equipment}
              d="M-1.5 -1 1.5 1V-1L-1.5 1Z"
              transform={`translate(${x} ${y})${upright ? ' rotate(90)' : ''}`}
            />
          ))}
        </svg>
        {vessels.map(({ name, x, y, width }) => (
          <p
            key={name}
            className={styles.name}
            style={{ '--x': x, '--y': y, '--width': width } as CSSProperties}
          >
            {name}
          </p>
        ))}
        <p className="visually-hidden">
          Water goes from the main tank through two parallel pumps and the heat exchanger to the return tank,
          and from there back to the main tank. A second loop heats the exchanger from the heating tank. Each
          loop has a bypass.
        </p>
        <ul className={styles.instruments}>
          {shown.map(({ tag, x, y, inside, content }) => (
            <li
              key={tag}
              className={`${styles.place} ${inside ? styles.plate : ''}`}
              style={{ '--x': x, '--y': y } as CSSProperties}
            >
              {content}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

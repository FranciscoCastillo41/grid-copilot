import styles from './Segments.module.css';

type Props<Key extends string> = {
  /** What is being chosen, for screen readers. */
  legend: string;
  options: readonly { key: Key; label: string }[];
  chosen: Key;
  onChoose: (key: Key) => void;
};

/** One choice out of a few, all in sight. The arrow keys move between them. */
export function Segments<Key extends string>({ legend, options, chosen, onChoose }: Props<Key>) {
  return (
    <fieldset className={styles.segments}>
      <legend className="visually-hidden">{legend}</legend>
      {options.map(({ key, label }) => (
        <label key={key} className={styles.segment}>
          <input
            type="radio"
            name={legend}
            className="visually-hidden"
            checked={key === chosen}
            onChange={() => onChoose(key)}
          />
          {label}
        </label>
      ))}
    </fieldset>
  );
}

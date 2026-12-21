import styles from './Kbd.module.css';

type Props = { keys: string };

const isMac = /mac|iphone|ipad/i.test(navigator.userAgent);
const NAMES: Record<string, string> = { mod: isMac ? '⌘' : 'Ctrl', enter: 'Enter', escape: 'Esc' };
const show = (key: string) => NAMES[key] ?? key.toUpperCase();

/** A shortcut as keycaps: "mod+k" is ⌘ K, "g a" is G then A. */
export function Kbd({ keys }: Props) {
  return (
    <span className={styles.keys}>
      {keys.split(/[+ ]/).map((key) => (
        <kbd key={key} className={styles.key}>
          {show(key)}
        </kbd>
      ))}
    </span>
  );
}

const keyOf = (name: string) => `grid-console draft ${name}`;

/** What the operator had typed there, if anything. Kept until the tab closes: a stray click must not lose a log entry. */
export function readDraft(name: string): string | null {
  try {
    return sessionStorage.getItem(keyOf(name));
  } catch {
    return null; // storage blocked: the text lives as long as its popup
  }
}

export function keepDraft(name: string, text: string): void {
  try {
    sessionStorage.setItem(keyOf(name), text);
  } catch {
    // Storage blocked: see above.
  }
}

/**
 * How well `query` matches `text`, or null if its letters are not all there in order. Lower is better: a match at
 * the start of a word beats one in the middle, and letters that sit together beat scattered ones.
 */
export function fuzzyScore(query: string, text: string): number | null {
  const needle = query.toLowerCase().replaceAll(' ', '');
  const hay = text.toLowerCase();
  let score = 0;
  let at = -1;
  for (const letter of needle) {
    const next = hay.indexOf(letter, at + 1);
    if (next === -1) return null;
    const startsWord = next === 0 || /[\s_-]/.test(hay[next - 1] ?? '');
    if (next !== at + 1) score += startsWord ? 1 : 3 + Math.min(10, next - at);
    at = next;
  }
  return score;
}

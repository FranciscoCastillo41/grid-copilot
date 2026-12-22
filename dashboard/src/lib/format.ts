/** A reading at the precision an operator can use: three significant decimals below 10, fewer above. */
export function formatValue(value: number): string {
  const size = Math.abs(value);
  const decimals = size >= 1000 ? 0 : size >= 100 ? 1 : size >= 10 ? 1 : 2;
  return value.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

/** "+8.2 σ": how far a reading is from its normal level, in the tag's own standard deviations. */
export function formatSigma(sigma: number): string {
  const size = Math.abs(sigma);
  if (size < 0.05) return '0.0 σ';
  const sign = sigma < 0 ? '−' : '+';
  return size >= 100 ? `>${sign}99 σ` : `${sign}${size.toFixed(1)} σ`;
}

/** A reading with its unit; switches say on or off. */
export const formatReading = (value: number, unit: string | null | undefined): string =>
  unit === 'boolean' ? (value === 0 ? 'Off' : 'On') : `${formatValue(value)}${unit ? ` ${unit}` : ''}`;

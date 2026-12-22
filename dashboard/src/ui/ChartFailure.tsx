import { Failure } from './Failure';

type Props = { error: Error; what?: 'chart' | 'diagram' };

/** The code that draws it could not be downloaded. */
export function ChartFailure({ error, what = 'chart' }: Props) {
  // Some browsers remember a module that failed to load, and a new release may have removed it: only a new page helps.
  return (
    <Failure
      title={`The ${what} could not be loaded`}
      error={error}
      action="Reload the page"
      onRetry={() => window.location.reload()}
    />
  );
}

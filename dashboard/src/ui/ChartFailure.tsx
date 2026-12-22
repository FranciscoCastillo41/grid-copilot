import { Failure } from './Failure';

type Props = { error: Error };

/** The chart's code could not be downloaded. */
export function ChartFailure({ error }: Props) {
  // Some browsers remember a module that failed to load, and a new release may have removed it: only a new page helps.
  return (
    <Failure
      title="The chart could not be loaded"
      error={error}
      action="Reload the page"
      onRetry={() => window.location.reload()}
    />
  );
}

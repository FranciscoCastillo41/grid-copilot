import type { ReactNode } from 'react';
import type { Explanation } from '@/api/schemas';
import { CAUSES, OUTDATED } from '@/lib/messages';
import styles from './CopilotPane.module.css';

type Props = {
  explanation: Explanation;
  outdated: boolean;
  /** Similar past incidents: they come right after the cause, because they are what operators trust most. */
  children: ReactNode;
};

const SOURCES: Record<Explanation['tool_calls'][number]['tool'], string> = {
  get_alert: 'this alarm',
  get_plant_status: 'plant status',
  get_tag_metadata: 'tag dictionary',
  get_similar_incidents: 'earlier alarms',
  get_eval_stats: 'detector test results',
};

/** One explanation.v1 in words: the cause and how sure, its evidence and where that came from, what to check. */
export function ExplanationView({ explanation, outdated, children }: Props) {
  const { cause, summary, evidence, checks, rule_out, tool_calls, generator } = explanation;
  const sourcesOf = (ids: readonly string[]) =>
    [...new Set(tool_calls.filter(({ id }) => ids.includes(id)).map(({ tool }) => SOURCES[tool]))].join(', ');
  return (
    <>
      <section>
        {outdated ? <p className={styles.quiet}>{OUTDATED}</p> : null}
        <h3 className={styles.cause}>
          {generator.kind === 'fallback' ? 'No checked answer' : CAUSES[cause.class]}
          {generator.kind === 'fallback' || cause.class === 'unknown' ? null : (
            <span className={styles.confidence}>, {cause.confidence} confidence</span>
          )}
        </h3>
        <p className={styles.prose}>{summary}</p>
        {generator.kind === 'fallback' ? null : <p className={styles.quiet}>{cause.reasoning}</p>}
        {cause.class === 'possible_cyberattack' ? (
          <p className={styles.prose}>Escalate to OT security. They decide what is reported.</p>
        ) : null}
      </section>
      {children}
      <section>
        <h3 className={styles.heading}>Evidence</h3>
        <ul className={styles.list}>
          {evidence.map(({ claim, sources }) => (
            <li key={claim}>
              {claim} <span className={styles.source}>{sourcesOf(sources)}</span>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h3 className={styles.heading}>Check</h3>
        <ol className={styles.list}>
          {checks.map((check, i) => (
            <li key={check}>
              <label className={styles.check}>
                <input type="checkbox" />
                <span className={styles.step}>{i + 1}.</span>
                <span>{check}</span>
              </label>
            </li>
          ))}
        </ol>
      </section>
      <section>
        <h3 className={styles.heading}>
          {cause.class === 'unknown' ? 'What would settle it' : 'What would rule it out'}
        </h3>
        <p className={styles.quiet}>{rule_out}</p>
      </section>
    </>
  );
}

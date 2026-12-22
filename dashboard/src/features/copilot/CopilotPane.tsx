import { useQuery } from '@tanstack/react-query';
import type { Ref } from 'react';
import { type CopilotAnswer, latestAnswer } from '@/api/explanation';
import { incidentQuery } from '@/api/incidents';
import type { components } from '@/gen/alerts-api';
import type { Silence } from '@/lib/freshness';
import { fieldMessage, securityPack } from '@/lib/messages';
import type { PlantTime } from '@/lib/time';
import { Failure } from '@/ui/Failure';
import { Panel } from '@/ui/Panel';
import { usePlantTime } from '@/ui/plantTime';
import { Skeleton } from '@/ui/Skeleton';
import styles from './CopilotPane.module.css';
import { ExplanationView } from './ExplanationView';
import { MessagePopup } from './MessagePopup';
import { SimilarIncidents } from './SimilarIncidents';

type Schemas = components['schemas'];
export type Message = 'fieldMessage' | 'securityPack';
type Props = {
  incident: Schemas['Incident'];
  tags: ReadonlyMap<string, Schemas['Tag']> | undefined;
  /** Why what is here may be out of date, or null while data is arriving. */
  silence: Silence | null;
  operator: string;
  popup: Message | null;
  onPopup: (popup: Message | null) => void;
  onSelect: (id: string) => void;
  headingRef: Ref<HTMLHeadingElement>;
};

const NO_TAGS: ReadonlyMap<string, Schemas['Tag']> = new Map();

/** Who wrote it and when. The fallback is written by code, so no model is credited with it. */
function advisory(answer: CopilotAnswer, time: PlantTime): string {
  if (answer.kind !== 'answer') return 'Advisory';
  const { kind, models } = answer.explanation.generator;
  const model = kind === 'llm' && models.explainer ? `${models.explainer}, ` : '';
  return `Advisory · ${model}${time.clock(answer.at)}`;
}

function whyNoAnswer(
  answer: Exclude<CopilotAnswer, { kind: 'answer' }>,
  { status }: Schemas['Incident'],
  silence: Silence | null,
): string {
  if (answer.kind === 'unreadable') {
    return `The copilot answered in a format this console cannot read (${answer.schema}).`;
  }
  if (silence?.kind === 'console') return 'Not known: this console is not receiving updates.';
  if (status === 'cleared' || status === 'resolved') return 'No explanation was written.';
  return 'Explanation pending. Everything else on this screen is ready to use.';
}

/** The likely cause and its evidence, what happened before, what to check, and the messages to send (DESIGN.md 8.11). */
export function CopilotPane({
  incident,
  tags = NO_TAGS,
  silence,
  operator,
  popup,
  onPopup,
  onSelect,
  headingRef,
}: Props) {
  const time = usePlantTime();
  const read = useQuery(incidentQuery(incident.id));
  const answer = latestAnswer(read.data?.events ?? []);
  const facts = {
    incident: { ...incident, ...(read.data?.events ? { events: read.data.events } : {}) },
    tags,
    answer: answer.kind === 'answer' ? answer : null,
    silence,
    operator,
    time,
  };
  return (
    <Panel title="Copilot" titleRef={headingRef} meta={advisory(answer, time)}>
      <div className={styles.body}>
        {read.isPending ? (
          <Skeleton rows={4} label="Loading explanation" />
        ) : !read.data ? (
          <Failure
            title="The explanation could not be loaded"
            error={read.error}
            onRetry={() => read.refetch()}
          />
        ) : answer.kind === 'answer' ? (
          <ExplanationView explanation={answer.explanation} outdated={answer.outdated}>
            <SimilarIncidents incident={incident} onSelect={onSelect} />
          </ExplanationView>
        ) : (
          <p className={styles.waiting}>{whyNoAnswer(answer, incident, silence)}</p>
        )}
        {answer.kind === 'answer' && read.data ? null : (
          <SimilarIncidents incident={incident} onSelect={onSelect} />
        )}
      </div>
      <footer className={styles.messages}>
        <MessagePopup
          kind="fieldMessage"
          label="Field message"
          text={fieldMessage(facts)}
          draftName={`fieldMessage ${incident.id} ${incident.reopens}`}
          open={popup === 'fieldMessage'}
          onOpenChange={(open) => onPopup(open ? 'fieldMessage' : null)}
        />
        <MessagePopup
          kind="securityPack"
          label="OT security pack"
          text={securityPack(facts)}
          draftName={`securityPack ${incident.id} ${incident.reopens}`}
          open={popup === 'securityPack'}
          onOpenChange={(open) => onPopup(open ? 'securityPack' : null)}
        />
      </footer>
    </Panel>
  );
}

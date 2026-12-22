import { processName, processOf } from '@/lib/incidents';
import { LinkButton } from './LinkButton';

type Props = { plant: string; tag: string | null; onOpenDiagram: () => void };

/** Where a tag is. It leads to the diagram of its process, when that is known. */
export function PlantProcess({ plant, tag, onOpenDiagram }: Props) {
  const place = `${plant} · ${processName(tag)}`;
  return processOf(tag) ? <LinkButton onClick={onOpenDiagram}>{place}</LinkButton> : place;
}

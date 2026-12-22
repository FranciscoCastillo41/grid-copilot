import { type PointerEvent, useRef, useState } from 'react';

type Options = {
  /** Where the view ends now. A drag counts until this changes, so letting go never flashes the old place. */
  place: number | null;
  /** The time one pixel is worth, given the width of what is dragged. */
  msPerPixel: (width: number) => number;
  /** Told how far the view moved, in ms, once let go. Returns whether that leads to another place. */
  onDrop: (by: number) => boolean;
};

/** Less than this is a click with an unsteady hand. */
const SLOP = 4;

/** Moving through time by dragging. Until it is let go only `offset` changes, so nothing is asked for on the way. */
export function useDrag({ place, msPerPixel, onDrop }: Options) {
  const grab = useRef<{ x: number; dragging: boolean } | null>(null);
  const [moved, setMoved] = useState<{ by: number; place: number | null } | null>(null);
  if (moved && moved.place !== place) setMoved(null);

  /** How far it has been dragged, in ms; null when it has not. */
  const drag = ({ clientX, currentTarget }: PointerEvent<HTMLElement>) => {
    if (!grab.current) return null;
    const pixels = grab.current.x - clientX;
    grab.current.dragging ||= Math.abs(pixels) >= SLOP;
    return grab.current.dragging ? pixels * msPerPixel(currentTarget.getBoundingClientRect().width) : null;
  };
  return {
    offset: moved?.by ?? 0,
    handlers: {
      onPointerDown: (event: PointerEvent<HTMLElement>) => {
        if (event.button !== 0) return;
        grab.current = { x: event.clientX, dragging: false };
        event.currentTarget.setPointerCapture(event.pointerId);
      },
      onPointerMove: (event: PointerEvent<HTMLElement>) => {
        const by = drag(event);
        if (by !== null) setMoved({ by, place });
      },
      onPointerUp: (event: PointerEvent<HTMLElement>) => {
        const by = drag(event);
        grab.current = null;
        if (by === null || !onDrop(by)) setMoved(null);
      },
      onPointerCancel: () => {
        grab.current = null;
        setMoved(null);
      },
    },
  };
}

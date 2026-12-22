import 'uplot/dist/uPlot.min.css';
import { type CSSProperties, type PointerEvent, useEffect, useEffectEvent, useRef } from 'react';
import UPlot from 'uplot';
import { density } from '@/gen/tokens';
import { formatValue } from '@/lib/format';
import { whenIdle } from '@/lib/idle';
import { isolated, labelledMarks, type Span, type Strip, scaleOf } from '@/lib/trend';
import { usePlantTime } from './plantTime';
import styles from './TrendStrip.module.css';
import { usePreferences } from './usePreferences';

type Props = {
  strip: Strip;
  /** When each step begins, plant time in ms. */
  times: readonly number[];
  range: Span;
  /** Each alarm's window, shaded. The same list until one changes. */
  shaded: readonly Span[];
  label: string;
  /** The one chart of a view, not one strip of a stack. */
  tall?: boolean;
  /** Only the lowest strip of a stack writes the times. */
  showTimes: boolean;
  /** The step marked, whichever strip or key points at it. */
  pointed: number | null;
  /** Told the plant time under the pointer. */
  onPoint: (ms: number | null) => void;
};

const seconds = (ms: number) => ms / 1000;

const dataOf = (times: readonly number[], { min, max }: Strip): UPlot.AlignedData => [
  times.map(seconds),
  [...max],
  [...min],
];

/** One quantity over time against what is normal for it, on canvas (DESIGN.md 8.4). */
export function TrendStrip(props: Props) {
  const { strip, times, range, shaded, label, showTimes, tall = false, pointed, onPoint } = props;
  const height = density[tall ? 'chart.tall' : 'chart.strip'];
  const { theme } = usePreferences();
  const time = usePlantTime();
  const box = useRef<HTMLDivElement>(null);
  const plot = useRef<UPlot | null>(null);

  const drawBehind = useEffectEvent(({ ctx, bbox, valToPos }: UPlot, colour: (name: string) => string) => {
    const x = (ms: number) =>
      Math.min(Math.max(valToPos(seconds(ms), 'x', true), bbox.left), bbox.left + bbox.width);
    const y = (value: number) => valToPos(value, 'y', true);
    ctx.save();
    ctx.fillStyle = colour('--bg-selected');
    for (const { from, to } of shaded) ctx.fillRect(x(from), bbox.top, x(to) - x(from), bbox.height);
    if (strip.band) {
      const top = y(strip.band.high);
      ctx.fillStyle = colour('--range-normal');
      ctx.fillRect(bbox.left, top, bbox.width, y(strip.band.low) - top);
    }
    ctx.fillStyle = colour('--border-strong');
    // The band covers the shading, so an alarm's start and end are ruled through both.
    // One that began before the time shown has no start to rule.
    for (const ms of shaded.flatMap(({ from, to }) => [from, to])) {
      if (ms >= range.from && ms <= range.to) ctx.fillRect(x(ms), bbox.top, devicePixelRatio, bbox.height);
    }
    ctx.restore();
  });
  const drawAlarmLine = useEffectEvent(({ ctx, bbox, valToPos }: UPlot, style: CSSStyleDeclaration) => {
    if (strip.line === undefined) return;
    const dash = Number.parseFloat(style.getPropertyValue('--space-1')) * devicePixelRatio;
    // On whole device pixels: between two, the line would fade into the background.
    const top = Math.round(valToPos(strip.line, 'y', true));
    ctx.save();
    ctx.fillStyle = style.getPropertyValue('--text-secondary');
    for (let left = bbox.left; left < bbox.left + bbox.width; left += 2 * dash) {
      ctx.fillRect(left, top, Math.min(dash, bbox.left + bbox.width - left), Math.ceil(devicePixelRatio));
    }
    ctx.restore();
  });
  const xRange = useEffectEvent((): [number, number] => [seconds(range.from), seconds(range.to)]);
  const yRange = useEffectEvent(() => scaleOf(strip));
  const ySplits = useEffectEvent((scale: readonly [number, number], share: number) =>
    labelledMarks(strip, scale, share),
  );
  const hoursAndMinutes = useEffectEvent((s: number) => time.clock(s * 1000).slice(0, 5));
  const isAlarmLine = useEffectEvent((value: number) => value === strip.line);
  const alone = useEffectEvent(() => isolated(strip));
  const firstData = useEffectEvent(() => dataOf(times, strip));

  const build = useEffectEvent((target: HTMLDivElement) => {
    const style = getComputedStyle(target);
    const colour = (name: string) => style.getPropertyValue(name);
    const width = Number.parseFloat(colour('--stroke-line'));
    const points = {
      show: true,
      size: 2 * width,
      fill: () => colour('--trend-primary'),
      filter: () => alone(),
    };
    const line = { stroke: () => colour('--trend-primary'), width, points };
    // Values closer together than this would touch.
    const digits = Number.parseFloat(style.fontSize);
    // Half a written time: closer to the edge it would be cut off.
    const halfTime = Number.parseFloat(style.lineHeight);
    const text = { font: style.font, stroke: () => colour('--text-tertiary'), ticks: { show: false } };
    const chart = new UPlot(
      {
        width: target.clientWidth,
        height: height + (showTimes ? density['chart.times'] : 0),
        padding: [0, 0, 0, 0],
        legend: { show: false },
        cursor: { show: false },
        scales: { x: { range: () => xRange() }, y: { range: () => yRange() } },
        series: [{}, { ...line }, { ...line }],
        bands: [{ series: [1, 2], fill: () => colour('--trend-primary') }],
        axes: [
          {
            ...text,
            show: showTimes,
            size: density['chart.times'],
            grid: { show: false },
            values: (u, splits) =>
              splits.map((s) =>
                u.valToPos(s, 'x') < u.over.clientWidth - halfTime ? hoursAndMinutes(s) : null,
              ),
          },
          {
            ...text,
            size: density['chart.axis'],
            splits: (_, __, low, high) => ySplits([low, high], digits / height),
            grid: {
              stroke: () => colour('--border-subtle'),
              width: 1,
              // The alarm line is drawn there instead.
              filter: (_, splits) => splits.map((value) => (isAlarmLine(value) ? null : value)),
            },
            values: (_, splits) => splits.map(formatValue),
          },
        ],
        hooks: {
          drawClear: [(u) => drawBehind(u, colour)],
          drawAxes: [(u) => drawAlarmLine(u, style)],
        },
      },
      firstData(),
      target,
    );
    plot.current = chart;
    const size = new ResizeObserver(() => chart.setSize({ width: target.clientWidth, height: chart.height }));
    size.observe(target);
    const dark = window.matchMedia('(prefers-color-scheme: dark)');
    const redraw = () => chart.redraw();
    dark.addEventListener('change', redraw);
    // Text on a canvas is not redrawn by itself when its font arrives.
    if (document.fonts.status !== 'loaded')
      void document.fonts.ready.then(() => plot.current === chart && redraw());
    return () => {
      size.disconnect();
      dark.removeEventListener('change', redraw);
      chart.destroy();
      plot.current = null;
    };
  });

  useEffect(() => {
    const target = box.current;
    if (!target) return;
    // When the browser is idle, one strip at a time: a key pressed while an alarm opens is answered first.
    let discard = () => {};
    const cancel = whenIdle(() => {
      discard = build(target);
    });
    return () => {
      cancel();
      discard();
    };
  }, []);

  // biome-ignore lint/correctness/useExhaustiveDependencies: another range, window or theme needs a redraw as new readings do
  useEffect(() => {
    plot.current?.setData(dataOf(times, strip));
  }, [times, strip, range.from, range.to, shaded, theme]);

  // biome-ignore lint/correctness/useExhaustiveDependencies: uPlot keeps the times it wrote until told to work them out again
  useEffect(() => {
    plot.current?.redraw(false, true);
  }, [time]);

  const place = pointed === null ? undefined : times[pointed];
  const share = place === undefined ? null : (place - range.from) / (range.to - range.from);
  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    const { right, width } = event.currentTarget.getBoundingClientRect();
    const plotWidth = width - density['chart.axis'];
    const ms = range.to - ((right - event.clientX) / plotWidth) * (range.to - range.from);
    onPoint(event.clientX < right - plotWidth ? null : ms);
  };

  return (
    <div
      className={`${styles.strip} ${tall ? styles.tall : ''} ${showTimes ? styles.withTimes : ''}`}
      role="img"
      aria-label={label}
      onPointerMove={onPointerMove}
      onPointerLeave={() => onPoint(null)}
    >
      {/* Its own box: a chart drawn while a second is pointed at must not land on top of the line. */}
      <div ref={box} />
      {share === null ? null : (
        <span className={styles.cursor} style={{ '--share': Math.max(0, share) } as CSSProperties} />
      )}
    </div>
  );
}

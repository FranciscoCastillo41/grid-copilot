/**
 * The boiler's piping, drawn by hand on a grid of `density.mimic.unit`. What is connected to what is the published HAI
 * graph (`links` in model/configs/graph.yaml, ADR 0016, CC BY-SA 4.0). It is kept there without directions, so
 * the arrows follow the tag descriptions in the dataset's manual. Coolers, drains and level switches carry no tag here
 * and are left out.
 */
export const WIDTH = 100;
export const HEIGHT = 63;

type Point = readonly [x: number, y: number];
/** Corner points in flow order; the arrow sits at the end. */
export type Pipe = readonly Point[];

export const pipes: readonly Pipe[] = [
  // Main tank, pump A, heat exchanger, return tank.
  [
    [14, 14],
    [37, 14],
  ],
  [
    [46, 14],
    [86, 14],
  ],
  // Pump B, beside pump A.
  [
    [17, 14],
    [17, 24],
    [27, 24],
    [27, 14],
  ],
  // Around the heat exchanger, back to the main tank.
  [
    [31, 14],
    [31, 2],
    [8, 2],
    [8, 10],
  ],
  // Return tank to main tank.
  [
    [92, 30],
    [92, 61],
    [8, 61],
    [8, 30],
  ],
  // Heating loop: heating tank, its pump, heat exchanger and back.
  [
    [48, 48],
    [66, 48],
    [66, 24],
    [46, 24],
  ],
  [
    [42, 26],
    [42, 42],
  ],
  // Around the heating loop.
  [
    [62, 48],
    [62, 57],
    [42, 57],
    [42, 54],
  ],
];

export type Vessel = { name: string; x: number; y: number; width: number; height: number };
export const vessels: readonly Vessel[] = [
  { name: 'Main tank', x: 2, y: 10, width: 12, height: 20 },
  { name: 'Heat exchanger', x: 37, y: 10, width: 9, height: 16 },
  { name: 'Return tank', x: 86, y: 10, width: 13, height: 20 },
  { name: 'Heating tank', x: 35, y: 42, width: 14, height: 12 },
];

export const pumps: readonly Point[] = [
  [22, 14],
  [22, 24],
  [56, 48],
];

/** `upright`: on a pipe that runs up or down. */
export const valves: readonly { at: Point; upright?: boolean }[] = [
  { at: [64, 14] },
  { at: [80, 14] },
  { at: [20, 2] },
  { at: [66, 35], upright: true },
  { at: [62, 53], upright: true },
  { at: [30, 61] },
];

/** Where an instrument's reading stands, and the short line that ties it to its pipe. */
export type Place = {
  tag: string;
  x: number;
  y: number;
  tap?: readonly [Point, Point];
  /** In a tank: on a plate, because the normal band would not stand out against the equipment. */
  inside?: boolean;
};
export const places: readonly Place[] = [
  { tag: 'P1_PP01AR', x: 17.5, y: 16.5 },
  { tag: 'P1_PP01BR', x: 17.5, y: 26.5 },
  { tag: 'P1_PCV02Z', x: 14.5, y: 3.5 },
  {
    tag: 'P1_PIT01',
    x: 47,
    y: 5,
    tap: [
      [49, 11],
      [49, 14],
    ],
  },
  {
    tag: 'P1_TIT01',
    x: 47,
    y: 16.5,
    tap: [
      [49, 14],
      [49, 16.5],
    ],
  },
  { tag: 'P1_PCV01Z', x: 60, y: 5 },
  {
    tag: 'P1_FT01',
    x: 68,
    y: 16.5,
    tap: [
      [72, 14],
      [72, 16.5],
    ],
  },
  { tag: 'P1_LCV01Z', x: 73.5, y: 5 },
  { tag: 'P1_LIT01', x: 86.5, y: 16.5, inside: true },
  { tag: 'P1_FCV03Z', x: 24, y: 52.5 },
  {
    tag: 'P1_FT03',
    x: 10,
    y: 52.5,
    tap: [
      [14, 58.5],
      [14, 61],
    ],
  },
  { tag: 'P1_TIT02', x: 36, y: 46.5, inside: true },
  { tag: 'P1_PP02R', x: 50, y: 50.5 },
  {
    tag: 'P1_PIT02',
    x: 68.5,
    y: 42,
    tap: [
      [66, 44],
      [68, 44],
    ],
  },
  { tag: 'P1_FCV01Z', x: 68.5, y: 33 },
  {
    tag: 'P1_FT02',
    x: 68.5,
    y: 24.5,
    tap: [
      [66, 27],
      [68, 27],
    ],
  },
  { tag: 'P1_FCV02Z', x: 64.5, y: 51 },
];

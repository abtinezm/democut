/**
 * The geometry of the house cut: one diagonal through the middle of a box.
 *
 * `d` runs along the blade (up and to the right), `n` across it. Both halves
 * of the outgoing picture slide apart along `n`, and shear a little along `d`,
 * the way two strips of film do under a splicer.
 */
const ANGLE = (28 * Math.PI) / 180;
const D = {x: Math.cos(ANGLE), y: -Math.sin(ANGLE)};
const N = {x: Math.sin(ANGLE), y: Math.cos(ANGLE)};

/** Share of the move spent drawing the blade, before anything opens. */
const BLADE = 0.3;
const SHEAR = 46;

const easeInOut = (t: number): number => (t < 0.5 ? 8 * t ** 4 : 1 - (-2 * t + 2) ** 4 / 2);

export type Cut = {
  readonly started: boolean;
  /** Half the width of the opening, in pixels. */
  readonly open: number;
  readonly half: (side: -1 | 1) => {readonly clipPath: string; readonly translate: string};
  readonly gap: string;
  /** Polygons of the Volt blade: one before it opens, two after. */
  readonly blades: readonly string[];
};

const points = (list: readonly (readonly [number, number])[]): string =>
  list.map(([x, y]) => `${x.toFixed(1)}px ${y.toFixed(1)}px`).join(', ');

export const cutAt = (progress: number, w: number, h: number): Cut => {
  const [cx, cy] = [w / 2, h / 2];
  const reach = w + h;
  const travel = cx * N.x + cy * N.y + 90;
  const drawn = Math.min(1, Math.max(0, progress / BLADE));
  const opened = easeInOut(Math.min(1, Math.max(0, (progress - BLADE) / (1 - BLADE))));
  const open = travel * opened;
  const at = (along: number, across: number): readonly [number, number] => [
    cx + D.x * along + N.x * across,
    cy + D.y * along + N.y * across,
  ];
  const band = (from: number, to: number, start = -reach, end = reach): string =>
    `polygon(${points([at(start, from), at(end, from), at(end, to), at(start, to)])})`;

  const thickness = 34 + 46 * Math.sin(Math.PI * Math.min(1, opened * 1.15));
  // The blade is a wedge while it travels: a stroke, not a bar.
  const span = Math.hypot(w, h) / 2 + 60;
  const tip = -span + 2 * span * drawn;
  const wedge = `polygon(${points([at(-span, -20), at(tip, -3), at(tip, 3), at(-span, 20)])})`;

  return {
    started: progress > 0,
    open,
    half: (side) => ({
      clipPath: side < 0 ? band(-2 * reach, 0) : band(0, 2 * reach),
      translate: `${(N.x * open + D.x * SHEAR * opened) * side}px ${
        (N.y * open + D.y * SHEAR * opened) * side
      }px`,
    }),
    gap: band(-open, open),
    blades:
      opened <= 0
        ? [wedge]
        : [band(-open - 2, -open + thickness), band(open - thickness, open + 2)],
  };
};

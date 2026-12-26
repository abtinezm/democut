import React from 'react';
import {AbsoluteFill} from 'remotion';
import type {LookTransition, Theme} from '../props';
import {clamp, easeInOut, easeOut, mix, noise, useLook} from './kit';

/**
 * How each look passes from one scene to the next. The two scenes overlap for
 * the frames Python counted; a move only decides who shows where, from `p`,
 * which runs linearly from 0 to 1.
 */
export type Move = React.FC<{
  readonly entering: boolean;
  readonly p: number;
  readonly theme: Theme;
  readonly children: React.ReactNode;
}>;

const [W, H] = [1080, 1920];

const Layer: React.FC<{readonly style?: React.CSSProperties; readonly children: React.ReactNode}> = ({style, children}) => (
  <AbsoluteFill style={style}>{children}</AbsoluteFill>
);

const Shape: React.FC<{readonly d: string; readonly fill: string; readonly style?: React.CSSProperties}> = ({d, fill, style}) => (
  <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} style={{position: 'absolute', inset: 0, ...style}}>
    <path d={d} fill={fill} />
  </svg>
);

const poly = (points: readonly (readonly [number, number])[]): string =>
  `polygon(${points.map(([x, y]) => `${x.toFixed(1)}px ${y.toFixed(1)}px`).join(',')})`;

/** The scene that leaves stays whole under the one that covers it. */
const under = (children: React.ReactNode) => <Layer>{children}</Layer>;

// -- riso ------------------------------------------------------------------
/** The sheet goes through both drums: accent, then ink, then the next page. */
const InkPass: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  if (!entering) {
    return under(children);
  }
  const lead = -300 + (W + 900) * p;
  const trail = lead - 420;
  return (
    <>
      <Layer style={{clipPath: `inset(0 ${W - clamp(trail / W) * W}px 0 0)`}}>{children}</Layer>
      {p < 1 ? (
        <>
          <Shape d={`M${trail} 0H${lead}l-40 ${H}H${trail}Z`} fill={c.accent} />
          <Shape d={`M${trail - 40} 0H${lead - 200}l-40 ${H}H${trail - 40}Z`} fill={c.accent2} style={{mixBlendMode: 'multiply'}} />
        </>
      ) : null}
    </>
  );
};

/** The next page is laid on the pile. */
const Sheet: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  const landed = easeOut(p * 1.25);
  return entering ? (
    <Layer
      style={{
        translate: `0px ${-(1 - landed) * H * 1.1}px`,
        rotate: `${-7 * (1 - landed)}deg`,
        boxShadow: p < 1 ? `0 26px 0 0 ${c.accent2}` : undefined,
      }}
    >
      {children}
    </Layer>
  ) : (
    under(children)
  );
};

// -- swiss -----------------------------------------------------------------
const HardCut: Move = ({entering, p, children}) => (
  <Layer style={{visibility: entering === p >= 0.5 ? 'visible' : 'hidden'}}>{children}</Layer>
);

/** Five columns of the grid change one after the other, without easing. */
const ColumnShift: Move = ({entering, p, children}) => {
  if (!entering) {
    return under(children);
  }
  const columns = 5;
  const w = W / columns;
  const d = Array.from({length: columns}, (_, index) => {
    const tall = clamp(p * 1.9 - index * 0.2) * H;
    const y = index % 2 === 0 ? 0 : H - tall;
    return `M${index * w} ${y}h${w + 1}v${tall}h${-w - 1}Z`;
  }).join('');
  return <Layer style={{clipPath: p < 1 ? `path("${d}")` : undefined}}>{children}</Layer>;
};

// -- neon ------------------------------------------------------------------
/** Blocks of the screen are rewritten in a scattered order. */
const PixelDissolve: Move = ({entering, p, children}) => {
  if (!entering) {
    return under(children);
  }
  const cell = 120;
  const parts: string[] = [];
  for (let y = 0; y < H / cell; y += 1) {
    for (let x = 0; x < W / cell; x += 1) {
      if (noise(x * 7.3 + y * 13.7) < p * 1.08) {
        parts.push(`M${x * cell} ${y * cell}h${cell}v${cell}h${-cell}Z`);
      }
    }
  }
  return <Layer style={{clipPath: p < 1 ? `path("${parts.join('') || 'M0 0Z'}")` : undefined}}>{children}</Layer>;
};

/** The signal drops: the picture is thrown sideways while bars tear across. */
const Glitch: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  const step = Math.floor(p * 8);
  const shown = entering === p >= 0.5;
  const throwX = [0, -36, 60, -96, 72, -36, 12, 0, 0][step];
  return (
    <>
      <Layer style={{visibility: shown ? 'visible' : 'hidden', translate: `${throwX}px 0px`}}>{children}</Layer>
      {entering && p < 0.9
        ? Array.from({length: 7}, (_, index) => {
            const y = Math.floor(noise(step * 9 + index) * 160) * 12;
            const tall = 12 * (1 + Math.floor(noise(step * 5 + index * 3) * 5));
            const x = Math.floor((noise(step * 3 + index * 11) - 0.3) * 60) * 12;
            return (
              <div
                // eslint-disable-next-line react/no-array-index-key
                key={index}
                style={{position: 'absolute', left: x, top: y, width: 720, height: tall, backgroundColor: index % 2 === 0 ? c.accent : c.accent2}}
              />
            );
          })
        : null}
    </>
  );
};

// -- clay ------------------------------------------------------------------
/** A ball of clay rolls through, and the next scene is what it uncovers. */
const BallRoll: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  if (!entering) {
    return under(children);
  }
  const r = 240 + 2100 * easeInOut(p);
  const x = -260 + 900 * easeOut(p);
  const y = H * 0.62;
  return (
    <>
      {p < 1 ? (
        <div
          style={{
            position: 'absolute',
            left: x - r - 90,
            top: y - r - 90,
            width: 2 * (r + 90),
            height: 2 * (r + 90),
            borderRadius: '50%',
            backgroundColor: c.accent,
            boxShadow: `inset 26px 30px 40px ${mix(c.accent, c.shine, 45)}, inset -34px -40px 50px ${mix(c.accent, c.ink, 45)}`,
          }}
        />
      ) : null}
      <Layer style={{clipPath: p < 1 ? `circle(${r}px at ${x}px ${y}px)` : undefined}}>{children}</Layer>
    </>
  );
};

/** One scene is pressed flat, and the next one drops onto it and settles. */
const Squash: Move = ({entering, p, children}) => {
  if (!entering) {
    const press = easeInOut(p * 1.7);
    return <Layer style={{transformOrigin: '50% 100%', scale: `${1 + 0.12 * press} ${1 - 0.5 * press}`}}>{children}</Layer>;
  }
  const fallen = clamp((p - 0.12) / 0.5);
  const after = clamp((p - 0.62) / 0.38);
  const give = Math.sin(after * Math.PI * 2) * 0.05 * (1 - after);
  return (
    <Layer
      style={{
        translate: `0px ${-(1 - fallen * fallen) * H * 1.05}px`,
        transformOrigin: '50% 100%',
        scale: `${1 + give} ${1 - give}`,
      }}
    >
      {children}
    </Layer>
  );
};

// -- editorial -------------------------------------------------------------
const PanelRise: Move = ({entering, p, children}) => {
  const t = easeInOut(p);
  return <Layer style={{translate: `0px ${entering ? (1 - t) * H : -t * H * 0.16}px`}}>{children}</Layer>;
};

/** The page turns behind a hairline of metal. */
const PageWipe: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  if (!entering) {
    return under(children);
  }
  const x = W * (1 - easeInOut(p));
  return (
    <>
      <Layer style={{clipPath: `inset(0 0 0 ${x}px)`}}>{children}</Layer>
      {p > 0 && p < 1 ? (
        <div style={{position: 'absolute', left: x - 5, top: 0, width: 10, height: H, backgroundColor: c.accent}} />
      ) : null}
    </>
  );
};

// -- blueprint -------------------------------------------------------------
/** The detail circle opens until the detail is the drawing. */
const DetailZoom: Move = ({entering, p, theme, children}) => {
  const {c, k} = useLook(theme);
  if (!entering) {
    return under(children);
  }
  const r = 40 + 1180 * easeInOut(p);
  return (
    <>
      <Layer style={{clipPath: p < 1 ? `circle(${r}px at 540px 760px)` : undefined}}>
        <Layer style={{scale: String(1 + 0.22 * (1 - easeOut(p))), transformOrigin: '540px 760px'}}>{children}</Layer>
      </Layer>
      {p < 1 ? (
        <svg width={W} height={H} style={{position: 'absolute', inset: 0}}>
          <circle cx={540} cy={760} r={r} fill="none" stroke={c.ink} strokeWidth={k('stroke') * 1.6} />
          <path d={`M${540 - r - 70} 760h110M${540 + r - 40} 760h110M540 ${760 - r - 70}v110M540 ${760 + r - 40}v110`} stroke={c.ink} strokeWidth={k('stroke')} />
        </svg>
      ) : null}
    </>
  );
};

/** The next sheet is pulled across the drafting table. */
const SheetSlide: Move = ({entering, p, theme, children}) => {
  const {c, k} = useLook(theme);
  const t = easeInOut(p);
  return (
    <Layer style={{translate: `${entering ? (1 - t) * W : -t * W}px 0px`}}>
      {children}
      {p < 1 ? <div style={{position: 'absolute', inset: 0, border: `${k('stroke')}px solid ${c.ink}`}} /> : null}
    </Layer>
  );
};

// -- scrapbook ---------------------------------------------------------------
/** The next page is slapped down, twelve drawings a second. */
const PhotoSlap: Move = ({entering, p, theme, children}) => {
  const {c, k} = useLook(theme);
  const q = Math.floor(p * 5) / 4;
  if (!entering) {
    return under(children);
  }
  const away = 1 - clamp(q);
  return p < 0.1 ? null : (
    <Layer
      style={{
        scale: String(1 + 0.42 * away),
        rotate: `${9 * away * Math.max(0.4, k('mess'))}deg`,
        translate: `${220 * away}px ${-420 * away}px`,
        boxShadow: away > 0 ? `0 0 0 26px ${c.caption_plate}` : undefined,
      }}
    >
      {children}
    </Layer>
  );
};

/** A page torn off from the left, its white core showing along the edge. */
const TapeRip: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  if (!entering) {
    return under(children);
  }
  const x = -160 + (W + 320) * (Math.floor(p * 7) / 6);
  const edge = (shift: number, seed: number): [number, number][] =>
    Array.from({length: 25}, (_, index) => [
      x + shift + (noise(index * 3.1 + seed) - 0.5) * 64 - index * 5,
      (index / 24) * H,
    ]);
  return (
    <>
      {p < 1 ? <Layer style={{clipPath: poly([[-400, 0], ...edge(54, 2), [-400, H]]), backgroundColor: c.caption_plate}}>{null}</Layer> : null}
      <Layer style={{clipPath: p < 1 ? poly([[-400, 0], ...edge(0, 1), [-400, H]]) : undefined}}>{children}</Layer>
    </>
  );
};

// -- breaking ----------------------------------------------------------------
/** Two slanted slabs cross the screen and the next subject is behind them. */
const SlabWipe: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  if (!entering) {
    return under(children);
  }
  const slant = 408;
  const x = -900 + (W + 1700) * p;
  const slab = (from: number, to: number): string => `M${from + slant} 0H${to + slant}L${to} ${H}H${from}Z`;
  return (
    <>
      <Layer style={{clipPath: p < 1 ? poly([[-3000, 0], [x + slant, 0], [x, H], [-3000, H]]) : undefined}}>{children}</Layer>
      {p < 1 ? (
        <>
          <Shape d={slab(x, x + 520)} fill={c.accent} />
          <Shape d={slab(x - 70, x + 60)} fill={c.ink} />
        </>
      ) : null}
    </>
  );
};

const Flash: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  const shown = entering === p >= 0.35;
  return (
    <>
      <Layer style={{visibility: shown ? 'visible' : 'hidden'}}>{children}</Layer>
      {entering && p >= 0.2 ? <Layer style={{backgroundColor: c.ink, opacity: p < 0.35 ? 1 : 1 - (p - 0.35) / 0.65}}>{null}</Layer> : null}
    </>
  );
};

// -- manga -------------------------------------------------------------------
/** The next panel is slammed in along a slanted gutter. */
const PanelSlam: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  if (!entering) {
    return under(children);
  }
  const t = easeOut(p * 1.4);
  const x = W + 260 - (W + 700) * t;
  const wedge = (shift: number) => poly([[x + 220 + shift, 0], [3000, 0], [3000, H], [x - 220 + shift, H]]);
  return (
    <>
      {p < 1 ? <Layer style={{clipPath: wedge(-74), backgroundColor: c.caption_ink}}>{null}</Layer> : null}
      {p < 1 ? <Layer style={{clipPath: wedge(-52), backgroundColor: c.caption_plate}}>{null}</Layer> : null}
      {p < 1 ? <Layer style={{clipPath: wedge(-16), backgroundColor: c.caption_ink}}>{null}</Layer> : null}
      <Layer style={{clipPath: p < 1 ? wedge(0) : undefined}}>
        <Layer style={{translate: `${(1 - t) * 300}px 0px`}}>{children}</Layer>
      </Layer>
    </>
  );
};

/** Two frames of focus lines, then the next panel. */
const FocusFlash: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  const shown = entering === p >= 0.5;
  const lines = Array.from({length: 64}, (_, index) => {
    const angle = ((index + noise(index)) / 64) * 2 * Math.PI;
    const near = 200 + 620 * Math.abs(p - 0.5) * 2 + 160 * noise(index * 5);
    const wide = 0.012 + 0.03 * noise(index * 3);
    const far = 1500;
    const to = (r: number, a: number) => `${(540 + r * Math.cos(a)).toFixed(0)} ${(860 + r * Math.sin(a)).toFixed(0)}`;
    return `M${to(near, angle)}L${to(far, angle - wide)} ${to(far, angle + wide)}Z`;
  }).join('');
  return (
    <>
      <Layer style={{visibility: shown ? 'visible' : 'hidden', scale: String(entering ? 1.12 - 0.12 * easeOut((p - 0.5) * 2) : 1 + 0.3 * p)}}>{children}</Layer>
      {entering && p < 1 ? (
        <>
          <Layer style={{backgroundColor: c.caption_plate, opacity: clamp(1 - Math.abs(p - 0.5) * 5)}}>{null}</Layer>
          <Shape d={lines} fill={c.caption_ink} />
        </>
      ) : null}
    </>
  );
};

// -- cinema --------------------------------------------------------------------
const Dissolve: Move = ({entering, p, children}) => (
  <Layer style={{opacity: entering ? easeInOut(p) : 1}}>{children}</Layer>
);

/** The bars close on one shot and open on the next. */
const Letterbox: Move = ({entering, p, theme, children}) => {
  const {c} = useLook(theme);
  const shown = entering === p >= 0.5;
  const shut = easeInOut(1 - Math.abs(p - 0.5) * 2) * (H / 2 + 4);
  return (
    <>
      <Layer style={{visibility: shown ? 'visible' : 'hidden'}}>{children}</Layer>
      {entering && p < 1 ? <Shape d={`M0 0H${W}V${shut}H0ZM0 ${H}H${W}V${H - shut}H0Z`} fill={c.bar} /> : null}
    </>
  );
};

export const MOVES: Readonly<Record<LookTransition, Move>> = {
  'ink-pass': InkPass,
  sheet: Sheet,
  'hard-cut': HardCut,
  'column-shift': ColumnShift,
  'pixel-dissolve': PixelDissolve,
  glitch: Glitch,
  'ball-roll': BallRoll,
  squash: Squash,
  'panel-rise': PanelRise,
  'page-wipe': PageWipe,
  'detail-zoom': DetailZoom,
  'sheet-slide': SheetSlide,
  'photo-slap': PhotoSlap,
  'tape-rip': TapeRip,
  'slab-wipe': SlabWipe,
  flash: Flash,
  'panel-slam': PanelSlam,
  'focus-flash': FocusFlash,
  dissolve: Dissolve,
  letterbox: Letterbox,
};

/** The move that opens a split hook of each look: its own, never the house blade. */
export const REVEALS = {
  'riso-zine': 'ink-pass',
  'swiss-brutal': 'column-shift',
  'neon-arcade': 'pixel-dissolve',
  'clay-pop': 'ball-roll',
  'editorial-luxe': 'page-wipe',
  blueprint: 'detail-zoom',
  scrapbook: 'tape-rip',
  'breaking-news': 'slab-wipe',
  manga: 'panel-slam',
  'cinema-noir': 'letterbox',
} as const satisfies Record<string, LookTransition>;

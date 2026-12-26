import React, {createContext, useContext, useMemo} from 'react';
import {AbsoluteFill, useCurrentFrame, useVideoConfig} from 'remotion';
import {face} from '../fonts';
import {pulseScale, ramp, shakeAt} from '../lib/beat';
import {MASK} from '../lib/mask';
import {WORDMARK} from '../wordmark';
import type {
  CaptionPop,
  Column,
  CommandPill,
  HeadlineBlock,
  LookFontRole,
  MotionProps,
  Outro,
  Overlay,
  Pulse,
  Rect,
  Run,
  Scene,
  StickerOverlay,
  Theme,
  Tone,
  WindowBox,
  Word,
} from '../props';

/**
 * What a look is made of. The house components keep the structure -- scenes,
 * timing, rectangles measured in Python, masks -- and hand each surface to the
 * kit of the look in the theme. A kit draws; it never moves or resizes the
 * proof or a readable text away from what `render-report.json` says.
 *
 * No colour is written here: they all come from `theme.look.palette`.
 */
export type Role = 'hook' | 'proof' | 'title' | 'end' | 'cover';

export type BackdropProps = {
  readonly theme: Theme;
  readonly role: Role;
  readonly pulses: readonly Pulse[];
  /** The proof's box when there is one, for art that hugs it. */
  readonly box: Rect | null;
  /** The headline's box: the art of a hook starts under it, or cuts its last line. */
  readonly title: (Rect & {readonly line?: number}) | null;
  readonly steady: boolean;
};

export type FrameProps = {
  readonly box: WindowBox;
  readonly theme: Theme;
  readonly background: string;
  readonly pulses: readonly Pulse[];
  readonly shakes: readonly number[];
  readonly steady: boolean;
  readonly opening: boolean;
  /** The inner card of a hook, the only frame allowed to lean. */
  readonly poster?: boolean;
  readonly children: React.ReactNode;
};

export type TitleProps = {
  readonly lines: readonly (readonly Run[])[];
  readonly size: number;
  readonly lineHeight: number;
  readonly theme: Theme;
  readonly delay: number;
  readonly role: Role;
  /** Set over a photograph: the look brings its own ground. */
  readonly photo?: boolean;
};

export type CaptionProps = {
  readonly item: CaptionPop;
  readonly theme: Theme;
  readonly layout: MotionProps['caption'];
  readonly column: Column;
};

export type LookKit = {
  readonly Backdrop: React.FC<BackdropProps>;
  readonly Frame: React.FC<FrameProps>;
  readonly Title: React.FC<TitleProps>;
  /** A headline over a later proof, on a plate of its own. */
  readonly Plate: React.FC<{readonly block: HeadlineBlock; readonly theme: Theme}>;
  readonly Caption: React.FC<CaptionProps>;
  readonly Sticker: React.FC<{readonly sticker: StickerOverlay; readonly theme: Theme; readonly since: number}>;
  /** How a sticker, a photo or a counter lands, moves and leaves. */
  readonly stick: (since: number, left: number, overlay: Overlay, theme: Theme) => React.CSSProperties;
  /** The surface of counters, photos and logos. */
  readonly card: (theme: Theme) => React.CSSProperties;
  /** The edge of the photograph a statement is printed over. */
  readonly photo?: (theme: Theme) => React.CSSProperties;
  readonly Pill: React.FC<{readonly pill: CommandPill; readonly theme: Theme}>;
  readonly Outro: React.FC<{readonly outro: Outro; readonly theme: Theme}>;
  /** What runs under the captions for the whole film. */
  readonly Footer?: React.FC<{readonly theme: Theme; readonly film: MotionProps}>;
  /** Over everything but the captions; never drawn while a mask is sampled. */
  readonly Front?: React.FC<{readonly theme: Theme; readonly role: Role}>;
  /** The block behind the last word of a terminal, when it is not a rectangle. */
  readonly result?: (theme: Theme) => React.CSSProperties;
  /** The timecode and disclosure chips. */
  readonly chip: (theme: Theme) => React.CSSProperties;
  /** Where a capture asks to look, in place of the viewfinder brackets. */
  readonly Focus?: React.FC<{readonly rect: Rect; readonly theme: Theme}>;
  /** A treatment of the pixels of a capture, applied under its masks. */
  readonly Media?: React.FC<{readonly theme: Theme; readonly children: React.ReactNode}>;
};

/** What a scene says about itself to the art around it: facts, never filler. */
export type Told = {
  readonly turn: number;
  readonly turns: number;
  readonly project: string;
  /** Whether the film is told in French: a look words its own labels in it. */
  readonly french: boolean;
  /** The film's, all scenes together: what a ticker runs through. */
  readonly facts: readonly string[];
  /** This scene's, short enough to be its label; empty when it shows none. */
  readonly label: string;
  readonly number: string;
  /** Whether that number was read on screen, or is only the scene's own. */
  readonly measured: boolean;
};

export const Telling = createContext<Told>({turn: 0, turns: 1, project: '', french: false, facts: [], label: '', number: '1', measured: false});

export const useTold = (): Told => useContext(Telling);

const isNumber = /(?<![\w.,-])\d{1,4}(?:[.,]\d{1,2})?(?![\w.,])/;

/** The figures and results a scene really shows, in order. */
const factsOf = (scene: Scene): string[] => {
  const shown = scene.overlays.flatMap((item) => {
    if (item.kind === 'counter') {
      return [`${item.prefix}${String(item.value).replace('.', ',')}${item.suffix} ${item.label}`.trim()];
    }
    return item.kind === 'sticker' ? [item.lines.join(' ')] : [];
  });
  const rows = scene.type === 'terminal' ? scene.rows.filter((row) => row.kind !== 'command').map((row) => row.text) : [];
  return [...shown, ...rows].map((text) => text.replace(/\s+/g, ' ').trim()).filter((text) => /[\p{L}\p{N}]/u.test(text));
};

/** Everything a look may print about the film, taken from the film. */
export const toldBy = (film: MotionProps, scene: Scene): Told => {
  const turn = film.scenes.indexOf(scene);
  const own = factsOf(scene);
  const figure = own.map((text) => text.match(isNumber)?.[0]).find((found) => found !== undefined);
  return {
    turn,
    turns: film.scenes.length,
    project: film.project,
    french: film.language.startsWith('fr'),
    facts: [...new Set(film.scenes.flatMap(factsOf))],
    label: own.find((text) => text.length <= 20) ?? '',
    // A scene without a figure of its own is numbered, as a page would be.
    number: figure ?? String(turn + 1),
    measured: figure !== undefined,
  };
};

/** The palette and the knobs of the look, typed the way they are used. */
export const useLook = (theme: Theme) => {
  const look = theme.look;
  if (!look) {
    throw new Error('a look component was drawn with the house theme');
  }
  return {
    c: look.palette,
    k: (name: string): number => Number(look.knobs[name] ?? 0),
    choice: (name: string): string => String(look.knobs[name] ?? ''),
    look,
  };
};

/** Repeatable noise in 0..1: the same film draws the same pixels twice. */
export const noise = (seed: number): number => {
  const value = Math.sin(seed * 127.1 + 311.7) * 43758.5453;
  return value - Math.floor(value);
};

export const clamp = (value: number): number => Math.min(1, Math.max(0, value));

export const easeOut = (t: number): number => 1 - (1 - clamp(t)) ** 3;

export const easeInOut = (t: number): number => {
  const p = clamp(t);
  return p < 0.5 ? 4 * p ** 3 : 1 - (-2 * p + 2) ** 3 / 2;
};

/** `share` percent of another colour in this one, for clay, steel and shade. */
export const mix = (colour: string, other: string, share: number): string =>
  `color-mix(in srgb, ${colour}, ${other} ${share}%)`;

/** Hold every drawing for `hold` frames, the way stop motion does. */
export const stepped = (frame: number, hold: number): number => Math.floor(frame / hold) * hold;

export const at = (rect: Rect): React.CSSProperties => ({
  position: 'absolute',
  left: rect.x,
  top: rect.y,
  width: rect.w,
  height: rect.h,
});

export const fill: React.CSSProperties = {position: 'absolute', inset: 0};

export const centred: React.CSSProperties = {
  ...fill,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
};

/** The whole frame as one SVG, for art. */
export const Art: React.FC<{readonly children: React.ReactNode; readonly style?: React.CSSProperties}> = ({
  children,
  style,
}) => (
  <svg width={1080} height={1920} viewBox="0 0 1080 1920" style={{...fill, ...style}}>
    {children}
  </svg>
);

/** How wide the gap and the line are, and how far the line runs, in heights of the C. */
const SLICE = {gap: 0.24, line: 0.095, reach: 0.68};

/**
 * DemoCut's own name, its C sliced as in the logo. The letter is really cut
 * open, so the line always runs over the end card's ground, whatever it is.
 */
const Sliced: React.FC<{readonly cut: NonNullable<Run['cut']>; readonly children: React.ReactNode}> = ({cut, children}) => {
  const frame = useCurrentFrame();
  const {dx, dy} = WORDMARK;
  const drawn = clamp((frame - cut.at + 1) / 5);
  const [margin, sheet] = [cut.h, cut.h * 12];
  const reach = cut.h * SLICE.reach;
  const ends = `x1="${-reach * dx}" y1="${-reach * dy}" x2="${reach * dx}" y2="${reach * dy}"`;
  const open = `<svg xmlns="http://www.w3.org/2000/svg" width="${sheet}" height="${sheet}" viewBox="${-sheet / 2} ${-sheet / 2} ${sheet} ${sheet}"><rect x="${-sheet / 2}" y="${-sheet / 2}" width="${sheet}" height="${sheet}" fill="${MASK.show}"/><line ${ends} stroke="${MASK.hide}" stroke-width="${cut.h * SLICE.gap * drawn}"/></svg>`;

  if (!drawn) {
    return <>{children}</>;
  }
  return (
    <>
      <div
        style={{
          // Room for what a look draws outside its letters.
          margin: -margin,
          padding: margin,
          maskImage: `url("data:image/svg+xml,${encodeURIComponent(open)}")`,
          maskMode: 'luminance',
          maskRepeat: 'no-repeat',
          maskSize: `${sheet}px ${sheet}px`,
          maskPosition: `${margin + cut.x - sheet / 2}px ${margin + cut.y - sheet / 2}px`,
        }}
      >
        {children}
      </div>
      <svg width={1} height={1} style={{position: 'absolute', left: cut.x, top: cut.y, overflow: 'visible'}}>
        <line
          x1={-reach * dx}
          y1={-reach * dy}
          x2={reach * dx * (2 * drawn - 1)}
          y2={reach * dy * (2 * drawn - 1)}
          stroke={cut.colour}
          strokeWidth={cut.h * SLICE.line}
        />
      </svg>
    </>
  );
};

/**
 * Lines of title type, word by word, on the grid Python measured: `children`
 * decides what a word looks like, never how wide it is.
 */
export const Words: React.FC<{
  readonly lines: readonly (readonly Run[])[];
  readonly size: number;
  readonly lineHeight: number;
  readonly theme: Theme;
  readonly children: (run: Run, place: {line: number; index: number; last: boolean}) => React.ReactNode;
  readonly line?: (line: number) => React.CSSProperties;
}> = ({lines, size, lineHeight, theme, children, line}) => {
  const {look} = useLook(theme);
  let index = 0;

  return (
    <>
      {lines.map((runs, row) => (
        <div
          // eslint-disable-next-line react/no-array-index-key
          key={row}
          style={{
            display: 'flex',
            columnGap: size * look.titleGap,
            height: lineHeight,
            width: 'fit-content',
            ...line?.(row),
          }}
        >
          {runs.map((run, word) => {
            const {role, scale} = run.accent ? theme.type.accent : theme.type.title;
            const place = {line: row, index: index++, last: row === lines.length - 1 && word === runs.length - 1};
            return (
              <div
                // eslint-disable-next-line react/no-array-index-key
                key={word}
                style={{
                  ...face(theme, role),
                  position: 'relative',
                  fontSize: size * scale,
                  lineHeight: `${lineHeight}px`,
                  letterSpacing: `${look.tracking}em`,
                  whiteSpace: 'pre',
                }}
              >
                {run.cut ? <Sliced cut={run.cut}>{children(run, place)}</Sliced> : children(run, place)}
              </div>
            );
          })}
        </div>
      ))}
    </>
  );
};

/**
 * The caption band. `plate` is the strip under the whole pop, `word` draws one
 * word given whether it is being said; both inherit the measured metrics.
 */
export const Band: React.FC<
  CaptionProps & {
    readonly align?: 'flex-start' | 'center';
    readonly enter?: (frame: number) => React.CSSProperties;
    readonly plate?: (frame: number) => React.ReactNode;
    readonly word: (word: Word, state: {active: boolean; since: number; index: number}) => React.ReactNode;
    /** The face of the word being said, when the look has one. */
    readonly spoken?: LookFontRole;
  }
> = ({item, theme, layout, column, align = 'center', enter, plate, word, spoken}) => {
  const frame = useCurrentFrame();
  const {look} = useLook(theme);

  return (
    <div
      style={{
        position: 'absolute',
        left: column.x,
        width: column.w,
        top: layout.top,
        height: layout.lineHeight,
        display: 'flex',
        justifyContent: align,
      }}
    >
      <div style={{position: 'relative', height: layout.lineHeight, ...enter?.(frame)}}>
        {plate?.(frame)}
        <div style={{position: 'relative', display: 'flex', columnGap: Math.round(item.size * look.wordGap)}}>
          {item.words.map((said, index) => {
            const now = frame + item.from;
            const active = now >= said.from && now < said.to;
            return (
              <div
                // eslint-disable-next-line react/no-array-index-key
                key={index}
                style={{
                  ...face(theme, active && spoken ? spoken : 'caption'),
                  position: 'relative',
                  height: layout.lineHeight,
                  padding: `0 ${Math.round(item.size * look.wordPadding)}px`,
                  fontSize: item.size,
                  lineHeight: `${layout.lineHeight}px`,
                  letterSpacing: `${look.tracking}em`,
                  whiteSpace: 'pre',
                }}
              >
                {word(said, {active, since: now - said.from, index})}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
};

/**
 * The proof's surface: solid from its first frame, hinged on its bottom edge
 * so that nothing it does ever reaches the captions, and dead still when QA
 * samples it.
 */
export const Surface: React.FC<
  FrameProps & {
    /** From 0 (away) to 1 (landed), and what away looks like. */
    readonly enter: (frame: number) => React.CSSProperties;
    readonly under?: React.ReactNode;
    readonly over?: React.ReactNode;
    readonly inner?: React.CSSProperties;
    readonly lean?: number;
    readonly beat?: boolean;
  }
> = ({box, theme, background, pulses, shakes, steady, opening, poster, children, enter, under, over, inner, lean = 0, beat = true}) => {
  const frame = useCurrentFrame();
  const [x, y] = shakeAt(frame, shakes, theme.energy);
  const punch = beat && !steady ? pulseScale(frame, pulses, theme.energy) : 1;

  return (
    <div
      style={{
        ...at(box),
        transformOrigin: '50% 100%',
        translate: steady ? undefined : `${x}px ${y}px`,
        scale: punch === 1 ? undefined : String(punch),
        rotate: poster && lean ? `${lean}deg` : undefined,
      }}
    >
      <div style={{...fill, transformOrigin: '50% 100%', ...(steady || opening ? {} : enter(frame))}}>
        {under}
        <div style={{...fill, overflow: 'hidden', borderRadius: box.radius, backgroundColor: background, ...inner}}>
          {children}
        </div>
        {over}
      </div>
    </div>
  );
};

/** The plates of a later headline: one per line, in and out as the look says. */
export const Plates: React.FC<{
  readonly block: HeadlineBlock;
  readonly theme: Theme;
  readonly plate: (line: number, since: number, gone: number) => React.CSSProperties;
  readonly word: (run: Run) => React.CSSProperties;
  readonly under?: (line: number) => React.ReactNode;
}> = ({block, theme, plate, word, under}) => {
  const frame = useCurrentFrame();
  const gone = clamp((frame - block.until) / 5);

  if (frame < block.at || gone >= 1) {
    return null;
  }
  return (
    <div style={{position: 'absolute', left: block.rect.x, top: block.rect.y, width: block.rect.w}}>
      {block.lines.map((runs, index) => (
        <div
          // eslint-disable-next-line react/no-array-index-key
          key={index}
          style={{
            position: 'relative',
            width: 'fit-content',
            marginBottom: 10,
            padding: `${block.paddingY}px ${block.paddingX}px`,
            transformOrigin: '0% 50%',
            ...plate(index, frame - block.at - index * 3, gone),
          }}
        >
          {under?.(index)}
          <Words lines={[runs]} size={block.size} lineHeight={block.lineHeight} theme={theme}>
            {(run) => <span style={{position: 'relative', ...word(run)}}>{run.text}</span>}
          </Words>
        </div>
      ))}
    </div>
  );
};

/** Text a sticker, a counter or a pill is set in. */
export const Label: React.FC<{
  readonly lines: readonly string[];
  readonly size: number;
  readonly theme: Theme;
  readonly role?: LookFontRole;
  readonly style?: React.CSSProperties;
}> = ({lines, size, theme, role = 'label', style}) => (
  <div
    style={{
      ...face(theme, role),
      position: 'relative',
      fontSize: size,
      lineHeight: `${Math.round(size * 0.98)}px`,
      letterSpacing: `${theme.look?.tracking ?? 0}em`,
      textAlign: 'center',
      whiteSpace: 'pre',
      ...style,
    }}
  >
    {lines.map((line) => (
      <div key={line}>{line}</div>
    ))}
  </div>
);

/** The end card's one command, typed in the mono Python measured it with. */
export const Typed: React.FC<{
  readonly pill: CommandPill;
  readonly theme: Theme;
  readonly colour: string;
  readonly caret: string;
}> = ({pill, theme, colour, caret}) => {
  const frame = useCurrentFrame();
  const total = pill.lines.reduce((sum, line) => sum + line.length, 0);
  let left = Math.round(ramp(frame, [pill.at + 4, pill.at + 4 + total / 2], [0, total]));

  return (
    <div style={{...centred, alignItems: 'flex-start', flexDirection: 'column', padding: '0 44px'}}>
      {pill.lines.map((line, index) => {
        const shown = Math.max(0, Math.min(line.length, left));
        const here = left >= 0 && (left < line.length || index === pill.lines.length - 1);
        left -= line.length;
        return (
          <div
            // eslint-disable-next-line react/no-array-index-key
            key={index}
            style={{
              ...face(theme, 'mono_bold'),
              display: 'flex',
              alignItems: 'center',
              height: pill.lineHeight,
              fontSize: pill.size,
              lineHeight: `${pill.lineHeight}px`,
              whiteSpace: 'pre',
              color: colour,
            }}
          >
            {line.slice(0, shown)}
            {here ? (
              <span
                style={{
                  width: pill.size * 0.5,
                  height: pill.size * 0.92,
                  marginLeft: 8,
                  backgroundColor: caret,
                  visibility: left < 0 || Math.floor(frame / 9) % 2 === 0 ? 'visible' : 'hidden',
                }}
              />
            ) : null}
          </div>
        );
      })}
    </div>
  );
};

/**
 * A real halftone: dots of one ink on a rotated screen whose area follows a
 * coverage. Past three quarters they touch and the paper is what is left.
 */
export const Dots: React.FC<{
  readonly rect: Rect;
  readonly pitch: number;
  readonly angle: number;
  readonly colour: string;
  /** Names the coverage, which is a function and cannot be compared. */
  readonly screen: string;
  /** Coverage at a point of the box, both in 0..1. */
  readonly cover: (u: number, v: number) => number;
  readonly round?: boolean;
  readonly style?: React.CSSProperties;
}> = ({rect, pitch, angle, colour, screen, cover, round = false, style}) => {
  const path = useMemo(() => {
    const [cos, sin] = [Math.cos((angle * Math.PI) / 180), Math.sin((angle * Math.PI) / 180)];
    const reach = Math.ceil(Math.hypot(rect.w, rect.h) / 2 / pitch) + 1;
    const parts: string[] = [];
    for (let row = -reach; row <= reach; row += 1) {
      for (let column = -reach; column <= reach; column += 1) {
        const x = rect.w / 2 + (column * cos - row * sin) * pitch;
        const y = rect.h / 2 + (column * sin + row * cos) * pitch;
        const [u, v] = [x / rect.w, y / rect.h];
        const r = pitch * Math.sqrt(clamp(cover(clamp(u), clamp(v))) * 0.52);
        const inside = x > -r && y > -r && x < rect.w + r && y < rect.h + r;
        if (r > 1.2 && inside) {
          parts.push(`M${(x - r).toFixed(1)} ${y.toFixed(1)}a${r.toFixed(1)} ${r.toFixed(1)} 0 1 0 ${(2 * r).toFixed(1)} 0a${r.toFixed(1)} ${r.toFixed(1)} 0 1 0 ${(-2 * r).toFixed(1)} 0`);
        }
      }
    }
    return parts.join('');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rect.w, rect.h, pitch, angle, screen]);

  return (
    <svg
      width={rect.w}
      height={rect.h}
      style={{
        position: 'absolute',
        left: rect.x,
        top: rect.y,
        overflow: 'hidden',
        clipPath: round ? 'circle(50%)' : undefined,
        ...style,
      }}
    >
      <path d={path} fill={colour} />
    </svg>
  );
};

/** Specks of one colour over everything below: paper through ink, or film. */
export const Specks: React.FC<{
  readonly colour: string;
  /** 0..1: how much of the surface they take. */
  readonly amount: number;
  readonly moving?: boolean;
  readonly fine?: number;
}> = ({colour, amount, moving = false, fine = 0.85}) => {
  const frame = useCurrentFrame();
  const {width, height} = useVideoConfig();
  const step = moving ? Math.floor(frame / 2) : 0;
  const id = `specks-${colour.replace(/\W/g, '')}-${Math.round(amount * 100)}`;

  if (amount <= 0) {
    return null;
  }
  return (
    <svg
      width={width + 80}
      height={height + 80}
      style={{position: 'absolute', left: -((step * 37) % 80), top: -((step * 53) % 80)}}
    >
      <filter id={id} x="0" y="0" width="100%" height="100%">
        <feTurbulence type="fractalNoise" baseFrequency={fine} numOctaves={2} seed={7} />
        <feColorMatrix values={`0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 5 0 0 ${(-3.85 + amount * 1.6).toFixed(2)}`} result="holes" />
        <feFlood floodColor={colour} />
        <feComposite in2="holes" operator="in" />
      </filter>
      <rect width="100%" height="100%" filter={`url(#${id})`} />
    </svg>
  );
};

/** The tone a caption is over right now: a pop can outlive the cut it straddles. */
export const toneAt = (item: CaptionPop, frame: number): Tone =>
  ([...item.tones].reverse().find(({at: from}) => item.from + frame >= from) ?? item.tones[0]).tone;

/** A flat ground, which is all a cover's margin may show. */
export const Ground: React.FC<{readonly colour: string; readonly children?: React.ReactNode}> = ({colour, children}) => (
  <AbsoluteFill style={{backgroundColor: colour, overflow: 'hidden'}}>{children}</AbsoluteFill>
);

/** The place a cover may draw in: 90 px of flat ground is read back around it. */
export const COVER: Rect = {x: 92, y: 92, w: 896, h: 1736};

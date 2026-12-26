import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {face} from '../fonts';
import type {MotionProps, Rect, Theme} from '../props';
import {
  Band,
  COVER,
  Ground,
  Label,
  Plates,
  Surface,
  Typed,
  Words,
  at,
  centred,
  clamp,
  fill,
  mix,
  stepped,
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * A cabinet in a dark room. Everything sits on a 12 px grid and moves by whole
 * cells; the numbers on the score line are the ones the demo printed.
 */
const CELL = 12;
/** Where the bricks start, under the captions. */
const FLOOR = 1794;

/** A corner cut in steps, which is what a round corner is on this machine. */
const STEP = (() => {
  const near = (n: number) => `${n * CELL}px`;
  const far = (n: number) => `calc(100% - ${n * CELL}px)`;
  const corner = [[0, 2], [1, 2], [1, 1], [2, 1], [2, 0]];
  return `polygon(${[
    ...corner.map(([x, y]) => `${near(x)} ${near(y)}`),
    ...[...corner].reverse().map(([x, y]) => `${far(x)} ${near(y)}`),
    ...corner.map(([x, y]) => `${far(x)} ${far(y)}`),
    ...[...corner].reverse().map(([x, y]) => `${near(x)} ${far(y)}`),
  ].join(',')})`;
})();

/** The terminal that lives in the machine: nobody sees it until it proves it. */
const GHOST = '..b........b..|...b......b...|.b.b.b.b.b.b..|............b.|b..a..........|....a........b|b....a........|....a..aaaa..b|b..a..........|............b.|.b.b.b.b.b.b..|...b......b...|..b.b....b.b..';
const SOLID = '..b........b..|...b......b...|.bbbbbbbbbbbb.|.bkkkkkkkkkkb.|bbkakkkkkkkkbb|bkkkakkkkkkkkb|bkkkkakkkkkkkb|bkkkakkaaaakkb|bbkakkkkkkkkbb|.bkkkkkkkkkkb.|.bbbbbbbbbbbb.|...b......b...|..bb......bb..';

const Creature: React.FC<{
  readonly theme: Theme;
  readonly x: number;
  readonly y: number;
  readonly cell: number;
  readonly solid: boolean;
}> = ({theme, x, y, cell, solid}) => {
  const {c, k} = useLook(theme);
  const rows = (solid ? SOLID : GHOST).split('|');
  const ink: Readonly<Record<string, string>> = {a: c.accent, b: c.accent2, k: c.bg};
  return (
    <svg
      width={14 * cell}
      height={13 * cell}
      shapeRendering="crispEdges"
      style={{position: 'absolute', left: x, top: y, overflow: 'visible', filter: `drop-shadow(0 0 ${k('glow') * 22}px ${c.accent2})`}}
    >
      {Object.keys(ink).map((key) => (
        <path
          key={key}
          fill={ink[key]}
          d={rows
            .flatMap((row, v) => [...row].map((dot, u) => (dot === key ? `M${u * cell} ${v * cell}h${cell}v${cell}h${-cell}z` : '')))
            .join('')}
        />
      ))}
    </svg>
  );
};

const Room: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c, k} = useLook(theme);
  return (
    <div style={{...fill, background: `radial-gradient(75% 46% at 45% 44%, color-mix(in srgb, ${c.accent} ${k('glow') * 40}%, transparent), transparent 78%)`}} />
  );
};

const Bricks: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c} = useLook(theme);
  return (
    <div
      style={{
        position: 'absolute',
        left: 0,
        right: 0,
        top: FLOOR,
        bottom: 0,
        background: [
          `linear-gradient(${c.accent2} 0 ${CELL}px, transparent ${CELL}px)`,
          `repeating-linear-gradient(0deg, ${c.bg} 0 ${CELL}px, transparent ${CELL}px 60px)`,
          `repeating-linear-gradient(90deg, ${c.bg} 0 ${CELL}px, transparent ${CELL}px 144px)`,
          mix(c.bg, c.accent, 46),
        ].join(','),
      }}
    />
  );
};

/** Two lines of score over the screen: the demo's figure, and where we are. */
const Score: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c} = useLook(theme);
  const {turn, project, number, measured, french} = useTold();
  const sides = [
    {key: 'left', name: '1UP', value: (measured ? number.replace(/\D/g, '') : '').padStart(6, '0'), tint: c.ink},
    {key: 'right', name: project.toUpperCase(), value: `${french ? 'NIVEAU' : 'LEVEL'} ${turn + 1}`, tint: c.accent3},
  ];
  return (
    <div style={{position: 'absolute', left: 60, width: 890, top: 50, display: 'flex', justifyContent: 'space-between'}}>
      {sides.map(({key, name, value, tint}) => (
        <div key={key} style={{...face(theme, 'display'), fontSize: 30, lineHeight: '46px', whiteSpace: 'pre', textAlign: key === 'right' ? 'right' : 'left', color: tint}}>
          <div style={{color: c.accent, fontSize: Math.min(30, 560 / name.length)}}>{name}</div>
          {value}
        </div>
      ))}
    </div>
  );
};

const Backdrop: React.FC<BackdropProps> = ({theme, role}) => {
  const {c} = useLook(theme);
  if (role === 'cover') {
    return (
      <Ground colour={c.bg}>
        <div style={{position: 'absolute', left: COVER.x, width: COVER.w, top: 1740, height: CELL, backgroundColor: c.accent2}} />
        <Creature theme={theme} x={640} y={1740 - 13 * 24} cell={24} solid />
      </Ground>
    );
  }
  return (
    <Ground colour={c.bg}>
      <Room theme={theme} />
      <Bricks theme={theme} />
      <Score theme={theme} />
    </Ground>
  );
};

/** The creature walks the film from end to end, and eats the time that passed. */
const Footer: React.FC<{readonly theme: Theme; readonly film: MotionProps}> = ({theme, film}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const size = 14 * 17;
  const walked = interpolate(frame, [0, film.output.durationInFrames - 30], [36, 1080 - size - 36], {extrapolateRight: 'clamp'});
  const x = stepped(walked, CELL);
  const proven = film.scenes[1] ? frame >= film.scenes[1].from : true;
  const hop = proven && film.scenes.some((scene) => frame >= scene.from && frame < scene.from + 8) ? 2 * CELL : 0;

  return (
    <>
      {Array.from({length: 14}, (_, index) => 60 + index * 72)
        .filter((dot) => dot > x + size + 10)
        .map((dot) => (
          <div key={dot} style={{position: 'absolute', left: dot, top: FLOOR - 84, width: 2 * CELL, height: 2 * CELL, backgroundColor: c.accent3}} />
        ))}
      <Creature theme={theme} x={x} y={FLOOR - 13 * 17 - hop + (Math.floor(frame / 8) % 2) * 5} cell={17} solid={proven} />
    </>
  );
};

/** Slabs of light behind the letters of a name, stacked down and right. */
const extrude = (colour: string, depth: number, glow: number): string =>
  [
    ...Array.from({length: Math.round(depth / 6)}, (_, index) => `${(index + 1) * 6}px ${(index + 1) * 6}px 0 ${colour}`),
    `${depth}px ${depth}px ${glow}px ${colour}`,
  ].join(',');

/** Accents of the arcade's capitals, in cells of an eighth of an em. */
const MARKS: Record<string, readonly (readonly [number, number])[]> = {
  '\u0301': [[4, -2], [3, -1]],
  '\u0300': [[2, -2], [3, -1]],
  '\u0302': [[3, -2], [2, -1], [4, -1]],
  '\u0308': [[1, -2], [5, -2]],
};

/**
 * The face squeezes an accented capital to the height of a small letter, which
 * reads as a mistake: the letter keeps its size and its accent is put on top.
 */
const Accented: React.FC<{readonly text: string; readonly size: number}> = ({text, size}) => (
  <>
    {Array.from(text.normalize('NFC')).map((letter, index) => {
      const [base, mark] = Array.from(letter.normalize('NFD'));
      const cells = MARKS[mark ?? ''];
      return cells ? (
        // eslint-disable-next-line react/no-array-index-key
        <span key={index} style={{position: 'relative'}}>
          {base}
          {cells.map(([x, y]) => (
            <span key={x} style={{position: 'absolute', left: (x * size) / 8, top: 0, translate: `0 ${(y * size) / 8}px`, width: size / 4, height: size / 8, backgroundColor: 'currentColor'}} />
          ))}
        </span>
      ) : (
        letter
      );
    })}
  </>
);

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, role, photo}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  const glow = `0 0 ${k('glow') * 50}px ${mix(c.accent2, c.bg, 20)}`;
  // A bad signal on the word that matters: loud when it lands, then a hum.
  const slip = Math.max(size * 0.05, stepped(26 - (frame - delay) * 1.6, 6));

  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={(line) => ({
        visibility: frame >= delay + line * 4 ? 'visible' : 'hidden',
        ...(photo ? {backgroundColor: c.bg} : {}),
      })}
    >
      {(run) => (
        <span
          style={{
            color: c.ink,
            textShadow: run.accent
              ? role === 'cover'
                ? extrude(c.accent, Math.round(size * 0.1), 0)
                : `${-slip}px 0 0 ${c.accent2}, ${slip}px 0 0 ${c.accent}`
              : role === 'cover'
                ? undefined
                : glow,
          }}
        >
          <Accented text={run.text} size={size} />
        </span>
      )}
    </Words>
  );
};

/** A block of light with stepped corners. */
const Block: React.FC<{
  readonly theme: Theme;
  readonly colour: string;
  readonly shade: string;
  readonly glow?: boolean;
  readonly children: React.ReactNode;
}> = ({theme, colour, shade, glow = false, children}) => {
  const {k} = useLook(theme);
  return (
    <div style={{...fill, filter: `drop-shadow(${CELL}px ${CELL}px 0 ${shade})${glow ? ` drop-shadow(0 0 ${k('glow') * 40}px ${colour})` : ''}`}}>
      <div style={{...centred, backgroundColor: colour, clipPath: STEP}}>{children}</div>
    </div>
  );
};

export const neonArcade: LookKit = {
  Backdrop,
  Title,
  Footer,
  Front: ({theme}) => {
    const {c, k} = useLook(theme);
    return (
      <div
        style={{
          ...fill,
          opacity: k('scanlines'),
          background: `repeating-linear-gradient(0deg, ${mix(c.bg, c.shade, 60)} 0 6px, transparent 6px 12px)`,
        }}
      />
    );
  },
  Frame: (props) => {
    const {theme} = props;
    const {c, k} = useLook(theme);
    return (
      <Surface
        {...props}
        enter={(frame) => ({translate: `0px ${stepped(-96 * (1 - clamp((frame + 1) / 5)), CELL)}px`})}
        // The tube is drawn around the picture, never over it: a mask must stay whole.
        under={
          <>
            <div style={{...fill, boxShadow: `0 0 ${k('glow') * 60}px ${CELL / 2}px ${c.accent2}`}} />
            <div style={{...fill, inset: -CELL, backgroundColor: c.accent2, clipPath: STEP}} />
          </>
        }
      />
    );
  },
  Focus: ({rect, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const close = stepped(48 * (1 - clamp((frame - 4) / 6)), CELL);
    return frame < 4 || frame > 50 ? null : (
      <div style={{...at({x: rect.x - 24 - close, y: rect.y - 24 - close, w: rect.w + 48 + 2 * close, h: rect.h + 48 + 2 * close}), border: `${CELL}px solid ${c.accent3}`, clipPath: 'polygon(0 0,60px 0,60px 100%,0 100%,0 0,100% 0,100% 100%,calc(100% - 60px) 100%,calc(100% - 60px) 0,100% 0)'}} />
    );
  },
  Plate: ({block, theme}) => {
    const {c} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(_, since, gone) => ({backgroundColor: c.bg, boxShadow: `inset 0 0 0 6px ${c.accent2}`, visibility: since >= 0 && gone === 0 ? 'visible' : 'hidden'})}
        word={(run) => ({color: run.accent ? c.accent3 : c.ink})}
      />
    );
  },
  Caption: (props) => {
    const {theme, item} = props;
    const {c} = useLook(theme);
    return (
      <Band
        {...props}
        align="flex-start"
        enter={(frame) => ({translate: `0px ${frame < 1 ? CELL : 0}px`})}
        plate={() => <div style={{...fill, inset: '4px -14px 0', backgroundColor: c.caption_plate}} />}
        word={(word, {active, since}) => (
          <>
            {active ? (
              <span style={{...fill, inset: `${since < 2 ? 0 : 6}px ${since < 2 ? -6 : 0}px 0`, backgroundColor: c.caption_active_bg}} />
            ) : null}
            {/* Accented capitals stand tall in this face: they set the middle of the line. */}
            <span style={{position: 'relative', top: item.size * 0.06, color: active ? c.caption_active_ink : c.caption_ink}}>{word.text}</span>
          </>
        )}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    const plain = sticker.shape === 'tape';
    return (
      <Block theme={theme} colour={plain ? c.accent2 : c.accent3} shade={c.accent}>
        <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.bg}} />
      </Block>
    );
  },
  // An insert coin: it blinks in twice, jumps one cell, and never leans.
  stick: (since, left) => ({
    visibility: since === 1 || left < 0 ? 'hidden' : 'visible',
    translate: `0px ${since < 3 ? 2 * CELL : since < 5 ? -CELL : 0}px`,
  }),
  card: (theme) => {
    const {c, k} = useLook(theme);
    return {backgroundColor: c.surface, color: c.accent3, borderRadius: 0, boxShadow: `inset 0 0 0 ${CELL}px ${c.accent2}, 0 0 ${k('glow') * 40}px ${c.accent2}`};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.ink, borderRadius: 0};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    return frame < pill.at ? null : (
      <div style={at(pill.rect)}>
        <div style={{...fill, backgroundColor: c.accent2, clipPath: STEP}} />
        <div style={{...fill, inset: CELL / 2, backgroundColor: c.surface, clipPath: STEP}} />
        <Typed pill={pill} theme={theme} colour={c.ink} caret={c.accent3} />
      </div>
    );
  },
  Outro: ({outro, theme}) => {
    const frame = useCurrentFrame();
    const {c, k} = useLook(theme);
    const {link} = outro;
    // The start button of a cabinet, which blinks because it wants a coin.
    const pressed = link && frame >= link.at + 14 && Math.floor((frame - link.at) / 12) % 2 === 1;
    const drop = (line: number) => stepped(-60 * (1 - clamp((frame - outro.at - line * 5 + 1) / 4)), CELL);
    const button: Rect | null = link ? {...link.rect, x: link.rect.x, w: Math.min(822, link.rect.w + 60)} : null;
    return (
      <>
        <div style={at(outro.rect)}>
          <Words
            lines={outro.lines}
            size={outro.size}
            lineHeight={outro.lineHeight}
            theme={theme}
            line={(line) => ({visibility: frame >= outro.at + line * 5 ? 'visible' : 'hidden', translate: `0px ${drop(line)}px`})}
          >
            {(run) => <span style={{color: c.ink, textShadow: extrude(c.accent, Math.round(outro.size * 0.12), k('glow') * 60)}}>{run.text}</span>}
          </Words>
        </div>
        {link && button && frame >= link.at ? (
          <div style={{...at(button), translate: pressed ? `0px ${CELL}px` : undefined}}>
            <Block theme={theme} colour={c.accent3} shade={mix(c.accent3, c.bg, 55)} glow>
              <Label lines={[link.text]} size={link.size} theme={theme} style={{color: c.bg}} />
            </Block>
          </div>
        ) : null}
      </>
    );
  },
};

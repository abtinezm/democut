import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {face} from '../fonts';
import type {MotionProps, Rect, Theme} from '../props';
import {
  Art,
  Band,
  Ground,
  Label,
  Plates,
  Surface,
  Typed,
  Words,
  at,
  centred,
  clamp,
  easeOut,
  fill,
  mix,
  noise,
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * An exercise book, glue and a pair of scissors. Paper is torn, tape is seen
 * through, and everything moves twelve times a second because a hand moved it.
 */
const PEN = {fill: 'none', strokeLinecap: 'round', strokeLinejoin: 'round'} as const;

/** Twelve drawings a second, whatever the film runs at. */
const useHand = (): number => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  return (Math.floor((frame * 12) / fps) * fps) / 12;
};

/** A torn edge that is the same tear every time it is drawn. */
const torn = (seed: number, bite = 7, steps = 15): string => {
  const points: string[] = [];
  const nick = (index: number) => (noise(seed * 31 + index) * bite).toFixed(1);
  for (let i = 0; i <= steps; i += 1) {
    points.push(`${((i / steps) * 100).toFixed(1)}% ${nick(i)}px`);
  }
  for (let i = 1; i < 6; i += 1) {
    points.push(`calc(100% - ${nick(i + 40)}px) ${(i / 6) * 100}%`);
  }
  for (let i = steps; i >= 0; i -= 1) {
    points.push(`${((i / steps) * 100).toFixed(1)}% calc(100% - ${nick(i + 60)}px)`);
  }
  for (let i = 5; i > 0; i -= 1) {
    points.push(`${nick(i + 90)}px ${(i / 6) * 100}%`);
  }
  return `polygon(${points.join(',')})`;
};

const ZIGZAG = `polygon(${[
  ...Array.from({length: 9}, (_, i) => `${i % 2 === 0 ? 0 : 3}% ${i * 12.5}%`),
  ...Array.from({length: 9}, (_, i) => `${i % 2 === 0 ? 100 : 97}% ${100 - i * 12.5}%`),
].join(',')})`;

const shadow = (theme: Theme): string => `drop-shadow(4px 9px 8px ${mix('transparent', theme.look?.palette.caption_active_ink ?? theme.terminalBackground, 36)})`;

const Tape: React.FC<{readonly theme: Theme; readonly x: number; readonly y: number; readonly turn: number; readonly w?: number}> = ({theme, x, y, turn, w = 240}) => {
  const {c, k} = useLook(theme);
  return (
    <div style={{position: 'absolute', left: x, top: y, width: w, height: 78, rotate: `${turn * (0.6 + 0.4 * k('mess'))}deg`, backgroundColor: mix(c.tape, 'transparent', 18), clipPath: ZIGZAG}} />
  );
};

const Page: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c} = useLook(theme);
  return (
    <div
      style={{
        ...fill,
        background: [
          `linear-gradient(90deg, transparent 176px, ${c.margin} 176px 181px, transparent 181px)`,
          `linear-gradient(${c.line} 0 4px, transparent 4px) 0 28px / 100% 128px`,
          `linear-gradient(${mix(c.line, 'transparent', 58)} 0 2px, transparent 2px) 0 28px / 100% 32px`,
          `linear-gradient(90deg, ${mix(c.line, 'transparent', 40)} 0 3px, transparent 3px) 52px 0 / 128px 100%`,
        ].join(','),
      }}
    />
  );
};

/** Papers a cut-out letter can come from, in the order the magazine had them. */
const useScraps = (theme: Theme): readonly (readonly [string, string])[] => {
  const {c} = useLook(theme);
  return [
    [c.accent, c.caption_plate],
    [c.caption_plate, c.caption_active_ink],
    [c.accent2, c.caption_plate],
    [c.caption_active_bg, c.caption_active_ink],
  ];
};

/** One word cut out of a magazine, letter by letter, each on its own scrap. */
const CutOut: React.FC<{readonly text: string; readonly theme: Theme; readonly size: number; readonly from: number; readonly start?: number}> = ({text, theme, size, from, start = 0}) => {
  const now = useHand();
  const {k} = useLook(theme);
  const scraps = useScraps(theme);
  return (
    <span style={{display: 'inline-flex', filter: shadow(theme)}}>
      {[...text].map((letter, index) => {
        const seed = index + start;
        const [paper, ink] = scraps[seed % scraps.length];
        const since = now - from - index * 1.5;
        return (
          <span
            // eslint-disable-next-line react/no-array-index-key
            key={index}
            style={{
              ...face(theme, index % 2 === 0 ? 'cut1' : 'cut2'),
              position: 'relative',
              display: 'inline-block',
              color: ink,
              rotate: `${(noise(seed + 3) - 0.5) * 11 * k('mess') + (since < 3 ? 14 : 0)}deg`,
              translate: `0px ${(noise(seed + 9) - 0.5) * size * 0.1 * k('mess')}px`,
              visibility: since >= 0 ? 'visible' : 'hidden',
            }}
          >
            <span style={{...fill, inset: `${size * 0.02}px ${-size * 0.045}px ${size * 0.0}px`, backgroundColor: paper, clipPath: torn(seed + 1, size * 0.055, 7)}} />
            <span style={{position: 'relative'}}>{letter}</span>
          </span>
        );
      })}
    </span>
  );
};

const Stroke: React.FC<{readonly d: string; readonly colour: string; readonly width: number; readonly from: number; readonly length?: number}> = ({d, colour, width, from, length = 12}) => {
  const now = useHand();
  const drawn = clamp((now - from + 1) / length);
  return drawn <= 0 ? null : <path d={d} {...PEN} stroke={colour} strokeWidth={width} pathLength={1} strokeDasharray="1 2" strokeDashoffset={1 - drawn} />;
};

const Backdrop: React.FC<BackdropProps> = ({theme, role, title, steady}) => {
  const {c, k} = useLook(theme);
  const {turn, label} = useTold();
  const from = steady ? -99 : 6;
  const lean = (degrees: number) => `${degrees * k('mess')}deg`;

  if (role === 'cover') {
    return (
      <Ground colour={c.bg}>
        <div style={{position: 'absolute', left: 120, top: 1180, width: 820, height: 560, backgroundColor: c.scrap, rotate: '-3deg', clipPath: torn(4, 16)}} />
      </Ground>
    );
  }
  const written = role === 'end' ? '' : label;
  return (
    <Ground colour={c.bg}>
      <Page theme={theme} />
      {role === 'end' && title ? (
        <div style={{position: 'absolute', left: -60, top: title.y - 40, width: 1010, height: title.h + 90, backgroundColor: c.scrap, rotate: lean(-3), clipPath: torn(4, 22)}} />
      ) : null}
      {role === 'title' && title ? (
        <>
          <div style={{position: 'absolute', left: 40, top: title.y - 60, width: 900, height: title.h + 120, backgroundColor: c.scrap, rotate: lean(2), clipPath: torn(turn + 5, 22)}} />
          <Tape theme={theme} x={-30} y={title.y - 90} turn={-36} />
          <Tape theme={theme} x={800} y={title.y - 80} turn={32} />
        </>
      ) : null}
      {written ? (
        <>
          <div style={{...face(theme, 'hand'), position: 'absolute', left: 210, top: 1560, fontSize: 104, lineHeight: 1, whiteSpace: 'nowrap', color: c.accent2, rotate: lean(-1.6)}}>{written}</div>
          <Art>
            <Stroke d={`M216 1676c120-22 260 14 ${Math.min(560, written.length * 40)}-10`} colour={c.accent} width={13} from={from + 4} />
            <Stroke d="M52 1560c-10 70 20 110 116 96m-44-44l46 42-40 48" colour={c.accent} width={13} from={from} />
          </Art>
        </>
      ) : null}
    </Ground>
  );
};

/** The scissors follow the dotted line, and the film ends when it is cut. */
const Footer: React.FC<{readonly theme: Theme; readonly film: MotionProps}> = ({theme, film}) => {
  const now = useHand();
  const {c} = useLook(theme);
  const x = interpolate(now, [0, film.output.durationInFrames - 20], [40, 960], {extrapolateRight: 'clamp'});
  const open = Math.floor(now / 2.5) % 4 < 2 ? 26 : 14;
  return (
    <Art>
      <path d={`M${x + 20} 1800H1100`} {...PEN} stroke={c.ink} strokeWidth={8} strokeDasharray="30 22" strokeDashoffset={x} />
      <path d={`M-10 1800H${x - 60}`} {...PEN} stroke={c.ink} strokeWidth={3} />
      {[1, -1].map((side) => (
        <g key={side} transform={`translate(${x} 1800) scale(-1 ${side}) rotate(${open})`} {...PEN}>
          <path d="M-84 0H70" stroke={c.ink} strokeWidth={15} />
          <ellipse cx={112} cy={12} rx={44} ry={29} stroke={c.accent} strokeWidth={18} />
        </g>
      ))}
    </Art>
  );
};

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, photo}) => {
  const now = useHand();
  const {c, k} = useLook(theme);

  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={(line) => ({
        rotate: `${(line % 2 === 0 ? -1.2 : 0.8) * k('mess')}deg`,
        transformOrigin: '20% 50%',
        ...(photo ? {backgroundColor: c.caption_plate, clipPath: torn(line + 2, 12), padding: `0 ${size * 0.2}px`} : {}),
      })}
    >
      {(run, {index}) =>
        run.accent ? (
          <CutOut text={run.text} theme={theme} size={size * 0.94} from={delay + index * 2} start={run.text.length} />
        ) : (
          <span style={{color: photo ? c.caption_ink : c.ink, visibility: now >= delay + index * 2.5 ? 'visible' : 'hidden'}}>{run.text}</span>
        )
      }
    </Words>
  );
};

/** A stripe of highlighter, wiped on by hand, a little out of true. */
const Marker: React.FC<{readonly theme: Theme; readonly size: number; readonly drawn: number}> = ({theme, size, drawn}) => {
  const {c} = useLook(theme);
  return (
    <span
      style={{
        ...fill,
        inset: `${size * 0.12}px 0 ${size * 0.06}px`,
        backgroundColor: c.caption_active_bg,
        borderRadius: '14px 30px 10px 26px',
        rotate: '-1.2deg',
        clipPath: `inset(-10% ${100 * (1 - drawn)}% -10% 0)`,
      }}
    />
  );
};

/** A strip torn off a sheet, with a shadow the tear casts too. */
const Strip: React.FC<{readonly theme: Theme; readonly seed: number; readonly inset?: string}> = ({theme, seed, inset = '0'}) => {
  const {c} = useLook(theme);
  return (
    <div style={{...fill, inset, filter: shadow(theme)}}>
      <div style={{...fill, backgroundColor: c.caption_plate, clipPath: torn(seed, 9, 24)}} />
    </div>
  );
};

const STAR = 'M0-104L28-42 96-34 46 12 58 80 0 48-58 80-46 12-96-34-28-42Z';

export const scrapbook: LookKit = {
  Backdrop,
  Title,
  Footer,
  Frame: (props) => {
    const {theme, poster} = props;
    const {c, k} = useLook(theme);
    const {turn} = useTold();
    const now = useHand();
    const side = turn % 2 === 0 ? 1 : -1;
    return (
      <Surface
        {...props}
        lean={2 * k('mess')}
        beat={false}
        enter={() => ({rotate: `${-9 * side * (1 - easeOut((now + 3) / 9))}deg`, translate: `0px ${-150 * (1 - easeOut((now + 3) / 9))}px`})}
        under={
          <>
            {poster ? null : <div style={{...fill, inset: '-14px -18px 10px', backgroundColor: c.scrap, rotate: `${1.7 * side * k('mess')}deg`}} />}
            <div style={{...fill, inset: -20, backgroundColor: c.caption_plate, boxShadow: `0 3px 5px ${mix('transparent', c.shade, 30)}, 8px 20px 36px ${mix('transparent', c.shade, 32)}`}} />
          </>
        }
        over={
          poster ? (
            <Tape theme={theme} x={330} y={-66} turn={-6} w={270} />
          ) : (
            <>
              <Tape theme={theme} x={-104} y={-52} turn={-38} />
              <Tape theme={theme} x={775} y={-52} turn={34} />
            </>
          )
        }
      />
    );
  },
  Focus: ({rect, theme}) => {
    const now = useHand();
    const {c} = useLook(theme);
    const [rx, ry] = [Math.min(440, rect.w / 2 + 30), rect.h / 2 + 24];
    const [x, y] = [rect.x + rect.w / 2, rect.y + rect.h / 2];
    return now > 56 ? null : (
      <svg width={1} height={1} style={{position: 'absolute', left: 0, top: 0, overflow: 'visible'}}>
        <Stroke
          d={`M${x - rx * 0.3} ${y - ry}C${x - rx * 1.3} ${y - ry * 1.05} ${x - rx * 1.2} ${y + ry * 1.1} ${x} ${y + ry}S${x + rx * 1.26} ${y - ry * 0.8} ${x + rx * 0.05} ${y - ry * 1.14}`}
          colour={c.accent}
          width={13}
          from={5}
        />
      </svg>
    );
  },
  Plate: ({block, theme}) => {
    const {c, k} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(line, since, gone) => ({
          rotate: `${(line % 2 === 0 ? -1.6 : 1.1) * k('mess') + (since < 3 ? -6 : 0)}deg`,
          visibility: since >= 0 ? 'visible' : 'hidden',
          translate: `${-1150 * gone ** 2}px 0px`,
        })}
        under={(line) => <Strip theme={theme} seed={line + 12} />}
        word={(run) => ({color: run.accent ? c.accent : c.caption_ink})}
      />
    );
  },
  Caption: (props) => {
    const {theme, item} = props;
    const {c, k} = useLook(theme);
    return (
      <Band
        {...props}
        enter={(frame) => ({rotate: `${(frame < 2.5 ? -3 : -1) * k('mess')}deg`})}
        plate={() => <Strip theme={theme} seed={item.from % 17} inset="4px -26px 0" />}
        word={(word, {active, since}) => (
          <>
            {active ? <Marker theme={theme} size={item.size} drawn={clamp((since + 1) / 5)} /> : null}
            <span style={{position: 'relative', color: active ? c.caption_active_ink : c.caption_ink}}>{word.text}</span>
          </>
        )}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    if (sticker.shape === 'burst') {
      return (
        <>
          <svg viewBox="-128 -128 256 256" preserveAspectRatio="none" style={{...fill, width: '100%', height: '100%', overflow: 'visible', filter: shadow(theme)}}>
            <path d={STAR} fill={c.caption_plate} stroke={c.caption_plate} strokeWidth={76} strokeLinejoin="round" />
            <path d={STAR} fill={c.accent} stroke={c.accent} strokeWidth={48} strokeLinejoin="round" />
          </svg>
          <div style={centred}>
            <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.caption_plate}} />
          </div>
        </>
      );
    }
    const tape = sticker.shape === 'tape';
    return tape ? (
      <div style={{...centred, backgroundColor: mix(c.tape, 'transparent', 10), clipPath: ZIGZAG}}>
        <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.caption_active_ink}} />
      </div>
    ) : (
      <div style={{...fill, filter: shadow(theme)}}>
        <div style={{...centred, backgroundColor: c.accent, clipPath: torn(5, 12)}}>
          <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.caption_plate}} />
        </div>
      </div>
    );
  },
  stick: (since, left, overlay, theme) => ({
    rotate: `${overlay.rotate * Number(theme.look?.knobs.mess ?? 1) + (since < 3 ? 12 : since < 5 ? -4 : 0)}deg`,
    scale: String((since < 3 ? 1.12 : 1) * (left < 0 ? 0 : 1)),
  }),
  card: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.caption_active_bg, color: c.caption_active_ink, borderRadius: 6, boxShadow: `0 0 0 16px ${c.caption_plate}, 8px 20px 30px 12px ${mix('transparent', c.shade, 32)}`};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.ink};
  },
  Pill: ({pill, theme}) => {
    const now = useHand();
    const {c, k} = useLook(theme);
    return now < pill.at ? null : (
      <div style={{...at(pill.rect), rotate: `${(now < pill.at + 3 ? 4 : 0.8) * k('mess')}deg`}}>
        <Strip theme={theme} seed={8} />
        <Typed pill={pill} theme={theme} colour={c.caption_ink} caret={c.accent} />
      </div>
    );
  },
  Outro: ({outro, theme}) => {
    const now = useHand();
    const {c, k} = useLook(theme);
    const {link} = outro;
    const arrow = (rect: Rect) => `M${rect.x + rect.w + 150} ${rect.y - 40}c50 60 20 130-90 118m52-58l-56 56 62 50`;
    return (
      <>
        <div style={at(outro.rect)}>
          <Words lines={outro.lines} size={outro.size} lineHeight={outro.lineHeight} theme={theme} line={(line) => (line === 0 ? {} : {marginLeft: 'auto'})}>
            {(run, {line, index}) => <CutOut text={run.text} theme={theme} size={outro.size * 0.94} from={outro.at + index * 6} start={line * 5} />}
          </Words>
        </div>
        {link && now >= link.at ? (
          <>
            <div style={{...at(link.rect), rotate: `${-2.4 * k('mess')}deg`}}>
              <Strip theme={theme} seed={3} inset="-6px -20px" />
              <Marker theme={theme} size={link.size} drawn={clamp((now - link.at) / 8)} />
              <div style={centred}>
                <Label lines={[link.text]} size={link.size} theme={theme} style={{color: c.caption_active_ink}} />
              </div>
            </div>
            <Art>
              <Stroke d={arrow(link.rect)} colour={c.accent} width={14} from={link.at + 6} />
            </Art>
          </>
        ) : null}
      </>
    );
  },
};

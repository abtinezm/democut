import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {slide} from '../lib/beat';
import type {Rect, Theme} from '../props';
import {
  Art,
  Band,
  Dots,
  Ground,
  Label,
  Plates,
  Specks,
  Surface,
  Typed,
  Words,
  at,
  centred,
  clamp,
  easeOut,
  fill,
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * Two inks, one cream paper, a register that is never quite right. Shadows and
 * gradients do not exist on this press: they are halftone, or a second ink.
 */
const TORN =
  'polygon(0 6%,8% 0,22% 5%,41% 1%,63% 6%,82% 0,100% 5%,99% 40%,100% 96%,84% 100%,61% 95%,38% 100%,17% 95%,1% 99%,1% 50%)';
const MULTIPLY: React.CSSProperties = {mixBlendMode: 'multiply'};
const HAND = {fill: 'none', strokeLinecap: 'round', strokeLinejoin: 'round'} as const;

/** A stroke of the pen, drawn over `length` frames from `from`. */
const Stroke: React.FC<{
  readonly d: string;
  readonly colour: string;
  readonly width: number;
  readonly from?: number;
  readonly length?: number;
}> = ({d, colour, width, from = -99, length = 9}) => {
  const frame = useCurrentFrame();
  const drawn = clamp((frame - from) / length);
  return drawn <= 0 ? null : (
    <path d={d} {...HAND} stroke={colour} strokeWidth={width} pathLength={1} strokeDasharray="1 2" strokeDashoffset={1 - drawn} />
  );
};

const Pencil: React.FC<{readonly theme: Theme; readonly x: number; readonly y: number; readonly turn: number}> = ({theme, x, y, turn}) => {
  const {c} = useLook(theme);
  return (
    <>
      <Art>
        <g transform={`translate(${x} ${y}) rotate(${turn})`}>
          <path d="M190-88H1300V88H190L0 0Z" fill={c.bg} />
          <path d="M190-30H1300V88H190Z" fill={c.accent} />
        </g>
      </Art>
      <Art style={MULTIPLY}>
        <g transform={`translate(${x} ${y}) rotate(${turn})`}>
          <path d="M190-88H1300V-30H190Z M190 32H1300V88H190Z" fill={c.accent2} />
          <path d="M190-88L150-60 178-30 142 0 178 30 150 62 190 88L0 0Z" fill="none" stroke={c.accent2} strokeWidth={10} strokeLinejoin="round" />
          <path d="M74-34L0 0 74 34 62 0Z" fill={c.accent2} />
        </g>
      </Art>
    </>
  );
};

const ball = (u: number, v: number): number => 1.05 - 1.12 * clamp(0.72 * v + 0.42 * (1 - u) - 0.08);

const Backdrop: React.FC<BackdropProps> = ({theme, role, title, steady}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  const {turn} = useTold();
  // The drum turns: the art creeps, it never jumps.
  const creep = steady ? 0 : frame * 0.35;
  const flipped = turn % 2 === 1;
  const m = k('misregistration');
  // A line of type is printed on paper, not on the densest part of a disc.
  const low = role === 'title' && title ? Math.max(700, title.y + title.h - 90) : 740;

  return (
    <Ground colour={c.bg}>
      {role === 'hook' ? (
        <>
          <Dots
            rect={{x: -90, y: title ? title.y + title.h + 26 : 730, w: 1220, h: 1220}}
            pitch={34}
            angle={22}
            colour={c.accent}
            screen="ball"
            cover={ball}
            round
            style={{...MULTIPLY, rotate: `${creep * 0.08}deg`}}
          />
          <Pencil theme={theme} x={236 - Math.min(26, creep)} y={1770} turn={-17} />
          <Art style={MULTIPLY}>
            <Stroke
              d="M40 1662c40-70 78-60 66-8s14 52 40 10 44-50 48-4 20 64 34 106"
              colour={c.accent2}
              width={15}
              from={4}
              length={22}
            />
          </Art>
        </>
      ) : null}
      {role === 'proof' ? (
        <>
          <Dots
            rect={{x: -40, y: -40, w: 1160, h: 1000}}
            pitch={34}
            angle={22}
            colour={c.accent}
            screen={`wedge-${flipped}`}
            cover={(u, v) => 2.1 - 2.6 * v - 0.9 * (flipped ? u : 1 - u)}
            style={MULTIPLY}
          />
          <Dots
            rect={{x: flipped ? -420 : 420, y: 1180 - creep * 0.3, w: 1080, h: 1080}}
            pitch={30}
            angle={52}
            colour={c.accent2}
            screen="moon"
            cover={(u, v) => 0.95 * (0.62 * u + 0.6 * v) - 0.22}
            round
            style={MULTIPLY}
          />
        </>
      ) : null}
      {role === 'title' || role === 'end' ? (
        <>
          <Dots
            rect={{x: flipped ? -300 : 260, y: low - creep * 0.4, w: 1040, h: 1040}}
            pitch={34}
            angle={22}
            colour={c.accent}
            screen={`disc-${flipped}`}
            cover={(u, v) => 0.98 * (0.75 * v + 0.42 * (flipped ? 1 - u : u)) - 0.14}
            round
            style={MULTIPLY}
          />
          <Dots
            rect={{x: flipped ? 420 : -330, y: 1200 + creep * 0.3, w: 900, h: 900}}
            pitch={30}
            angle={52}
            colour={c.accent2}
            screen="moon-low"
            cover={(u, v) => 0.9 * v + 0.2 * (1 - u) - 0.05}
            round
            style={{...MULTIPLY, translate: `${m * 0.4}px 0px`}}
          />
        </>
      ) : null}
      {role === 'cover' ? (
        <Dots
          rect={{x: 110, y: 980, w: 800, h: 800}}
          pitch={34}
          angle={22}
          colour={c.accent}
          screen="ball"
          cover={ball}
          round
          style={MULTIPLY}
        />
      ) : null}
      {role === 'cover' ? null : <Specks colour={c.bg} amount={k('grain')} />}
    </Ground>
  );
};

/** One word through both drums, the second a few pixels late. */
const Inked: React.FC<{
  readonly text: string;
  readonly accent: boolean;
  readonly theme: Theme;
  readonly size: number;
  /** 0..1 of the second pass, and how far out it starts. */
  readonly pass?: number;
}> = ({text, accent, theme, size, pass = 1}) => {
  const {c, k} = useLook(theme);
  // The offset is set at poster size; small type gets its share of it.
  const m = k('misregistration') * Math.min(1, size / 150) * (1 + 2.4 * (1 - pass));
  const over: React.CSSProperties = {position: 'absolute', left: 0, top: 0, ...MULTIPLY};

  return (
    <span style={{display: 'inline-block', position: 'relative'}}>
      <span style={{color: c.accent, display: 'inline-block', translate: `${m}px ${m * 0.8}px`, opacity: pass > 0 ? 1 : 0}}>{text}</span>
      <span
        style={
          accent
            ? {...over, color: 'transparent', WebkitTextStroke: `${Math.max(3, size * 0.036)}px ${c.accent2}`}
            : {...over, color: c.accent2}
        }
      >
        {text}
      </span>
    </span>
  );
};

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, photo}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);

  return (
    <div style={photo ? undefined : MULTIPLY}>
      <Words
        lines={lines}
        size={size}
        lineHeight={lineHeight}
        theme={theme}
        line={(line) => ({
          position: 'relative',
          clipPath: delay < 0 ? undefined : `inset(-20% ${(1 - easeOut((frame - delay - line * 4) / 8)) * 104}% -20% -4%)`,
          ...(photo ? {backgroundColor: c.bg, padding: `0 ${size * 0.12}px`} : {}),
        })}
      >
        {(run, {line}) => (
          <Inked
            text={run.text}
            accent={run.accent}
            theme={theme}
            size={size}
            pass={delay < 0 ? 1 - Math.exp(-(frame + 3) / 3.2) : easeOut((frame - delay - 5 - line * 4) / 7)}
          />
        )}
      </Words>
    </div>
  );
};

/** The loop of a felt pen around what matters, and the arrow that found it. */
const Focus: React.FC<{readonly rect: Rect; readonly theme: Theme}> = ({rect, theme}) => {
  const {c} = useLook(theme);
  const [rx, ry] = [Math.min(430, rect.w / 2 + 26), rect.h / 2 + 24];
  const [x, y] = [rect.x + rect.w / 2, rect.y + rect.h / 2];
  const frame = useCurrentFrame();

  return frame > 52 ? null : (
    <svg width={1} height={1} style={{position: 'absolute', left: 0, top: 0, overflow: 'visible', ...MULTIPLY}}>
      <Stroke
        d={`M${x - rx * 0.2} ${y - ry * 1.06}C${x - rx * 1.3} ${y - ry * 1.1} ${x - rx * 1.2} ${y + ry * 1.12} ${x} ${y + ry}S${x + rx * 1.24} ${y - ry * 0.7} ${x + rx * 0.1} ${y - ry * 1.12}`}
        colour={c.accent2}
        width={12}
        from={5}
        length={13}
      />
    </svg>
  );
};

const STAR = 'M0-145L30-108 72-126 82-81 126-72 108-30 145 0 108 30 126 72 82 81 72 126 30 108 0 145-30 108-72 126-82 81-126 72-108 30-145 0-108-30-126-72-82-81-72-126-30-108Z';

export const risoZine: LookKit = {
  Backdrop,
  Title,
  Focus,
  Frame: (props) => {
    const {theme, poster} = props;
    const {fps} = useVideoConfig();
    const {c, k} = useLook(theme);
    const slab = 8 + k('misregistration') * 0.8;
    return (
      <Surface
        {...props}
        lean={-1.2}
        enter={(frame) => {
          const landed = slide(frame + 1, fps);
          return {translate: `0px ${-110 * (1 - landed)}px`, rotate: `${-2.4 * (1 - landed)}deg`};
        }}
        under={<div style={{...fill, translate: `${slab}px ${poster ? slab : 4}px`, backgroundColor: c.accent2, ...MULTIPLY}} />}
        over={<div style={{...fill, boxShadow: `inset 0 0 0 5px ${c.accent2}`}} />}
      />
    );
  },
  Media: ({theme, children}) => {
    const {c} = useLook(theme);
    return (
      <div style={{...fill, isolation: 'isolate'}}>
        <div style={{...fill, filter: 'grayscale(1) contrast(1.2)'}}>{children}</div>
        <div style={{...fill, backgroundColor: c.ink, mixBlendMode: 'lighten'}} />
        <div style={{...fill, backgroundColor: c.bg, ...MULTIPLY}} />
      </div>
    );
  },
  Plate: ({block, theme}) => {
    const {c} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(line, since, gone) => ({
          backgroundColor: c.bg,
          clipPath: TORN,
          rotate: `${line % 2 === 0 ? -1.4 : 0.9}deg`,
          translate: `${-1100 * ((1 - easeOut((since + 1) / 7)) ** 2 + gone ** 2)}px 0px`,
        })}
        word={(run) => (run.accent ? {backgroundColor: c.caption_active_bg, color: c.caption_active_ink} : {color: c.accent2})}
      />
    );
  },
  Caption: (props) => {
    const {theme, item} = props;
    const {c, k} = useLook(theme);
    const off = 3 + k('misregistration') * 0.4;
    return (
      <Band
        {...props}
        align="flex-start"
        enter={(frame) => ({scale: String(1 + 0.12 * (1 - clamp((frame + 1) / 3))), transformOrigin: '0% 50%'})}
        plate={() => <div style={{position: 'absolute', inset: '2px -16px 0px -10px', backgroundColor: c.caption_plate, clipPath: TORN}} />}
        word={(word, {active, since}) => (
          <>
            {active ? (
              <span
                style={{
                  position: 'absolute',
                  inset: `${item.size * 0.12}px 0 ${item.size * 0.06}px`,
                  backgroundColor: c.caption_active_bg,
                  translate: `${off}px ${off * 0.6}px`,
                  rotate: '-1deg',
                  scale: String(1 + 0.12 * (1 - clamp((since + 1) / 3))),
                }}
              />
            ) : null}
            <span style={{position: 'relative', color: active ? c.caption_active_ink : c.caption_ink}}>{word.text}</span>
          </>
        )}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    if (sticker.shape === 'tape') {
      return (
        <>
          <div style={{...fill, inset: '10px -10px -10px 10px', backgroundColor: c.accent, ...MULTIPLY, clipPath: TORN}} />
          <div style={{...centred, backgroundColor: c.bg, clipPath: TORN}}>
            <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.ink}} />
          </div>
        </>
      );
    }
    return (
      <>
        {sticker.shape === 'burst' ? (
          <svg viewBox="-145 -145 290 290" preserveAspectRatio="none" style={{...fill, width: '100%', height: '100%', overflow: 'visible'}}>
            <path d={STAR} fill={c.bg} transform="scale(1.08)" />
            <path d={STAR} fill={c.accent} />
          </svg>
        ) : (
          <>
            <div style={{...fill, backgroundColor: c.accent, borderRadius: 10, boxShadow: `0 0 0 9px ${c.bg}`}} />
            <div style={{...fill, inset: '10px 2px 2px 10px', translate: '6px 6px', borderRadius: 10, boxShadow: `inset 0 0 0 6px ${c.accent2}`, ...MULTIPLY}} />
          </>
        )}
        <div style={centred}>
          <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.caption_active_ink}} />
        </div>
      </>
    );
  },
  stick: (since, left, overlay) => ({
    // Stamped by hand: two frames down, one of bounce, and it stays.
    scale: String((since < 1 ? 1.5 : since < 2 ? 1.14 : since < 4 ? 0.96 : 1) * clamp((left + 5) / 5)),
    rotate: `${overlay.rotate}deg`,
  }),
  card: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.caption_active_bg, color: c.caption_active_ink, boxShadow: `0 0 0 9px ${c.bg}, 14px 14px 0 9px ${c.accent2}`};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.ink};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const landed = clamp((frame - pill.at + 1) / 3);
    return landed <= 0 ? null : (
      <div style={{...at(pill.rect), scale: String(1.14 - 0.14 * landed)}}>
        <div style={{...fill, translate: '12px 12px', backgroundColor: c.accent, ...MULTIPLY}} />
        <div style={{...fill, backgroundColor: c.bg, boxShadow: `inset 0 0 0 6px ${c.accent2}`}} />
        <Typed pill={pill} theme={theme} colour={c.ink} caret={c.accent} />
      </div>
    );
  },
  Outro: ({outro, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const {link} = outro;
    const slam = (delay: number) => 1 + 0.5 * (1 - clamp((frame - outro.at - delay + 1) / 4)) ** 2;
    const right = link ? link.rect.x + link.rect.w : 0;
    const y = link ? link.rect.y + link.rect.h : 0;

    return (
      <>
        <div style={{...at(outro.rect), ...MULTIPLY}}>
          <Words
            lines={outro.lines}
            size={outro.size}
            lineHeight={outro.lineHeight}
            theme={theme}
            line={(line) => ({
              position: 'relative',
              marginLeft: line === 0 ? 0 : 'auto',
              // The second word overprints the first, which is the whole point.
              translate: line === 0 ? '0px 0px' : `0px ${-outro.lineHeight * 0.2}px`,
              scale: String(slam(line * 5)),
              visibility: frame >= outro.at + line * 5 ? 'visible' : 'hidden',
              ...MULTIPLY,
            })}
          >
            {(run, {line}) => <span style={{color: line === 0 ? c.accent : c.accent2}}>{run.text}</span>}
          </Words>
        </div>
        {link && frame >= link.at ? (
          <>
            <div style={{...at(link.rect), rotate: '-4deg', transformOrigin: '0% 50%', scale: `${easeOut((frame - link.at + 2) / 6)} 1`}}>
              <div style={{...fill, inset: '-6px -26px', backgroundColor: c.bg, clipPath: TORN}} />
              <div style={centred}>
                <LinkText text={link.text} size={link.size} theme={theme} />
              </div>
            </div>
            <Art style={MULTIPLY}>
              <Stroke
                d={`M${right + 70} ${y - 116}c84 26 66 128-52 118m34-46l-40 44 44 38`}
                colour={c.accent2}
                width={14}
                from={link.at + 5}
                length={10}
              />
            </Art>
          </>
        ) : null}
      </>
    );
  },
};

const LinkText: React.FC<{readonly text: string; readonly size: number; readonly theme: Theme}> = ({text, size, theme}) => (
  <Words lines={[[{text, accent: false}]]} size={size} lineHeight={size * 1.2} theme={theme}>
    {(run) => <Inked text={run.text} accent={false} theme={theme} size={size} />}
  </Words>
);

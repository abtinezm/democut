import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {slide} from '../lib/beat';
import type {Theme} from '../props';
import {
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
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * Everything is modelled by hand under one lamp, top left. A shape is an alpha;
 * the kiln below gives it its thickness, its finger marks and its shadow.
 */
const [BIG, SMALL, SMOOTH] = ['url(#kiln-big)', 'url(#kiln-small)', 'url(#kiln-smooth)'];

const Kiln: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c, k} = useLook(theme);
  const puff = k('puff');
  const recipes = [
    {id: 'kiln-big', blur: 16, relief: 26, marks: 0.09, drop: [16, 30, 17]},
    {id: 'kiln-small', blur: 7, relief: 12, marks: 0, drop: [7, 13, 8]},
    {id: 'kiln-smooth', blur: 16, relief: 26, marks: 0, drop: [0, 0, 0]},
  ];
  return (
    <svg width={0} height={0} style={{position: 'absolute'}}>
      <defs>
        {recipes.map(({id, blur, relief, marks, drop: [dx, dy, soft]}) => (
          <filter key={id} id={id} x="-20%" y="-30%" width="145%" height="190%" colorInterpolationFilters="sRGB">
            <feGaussianBlur in="SourceAlpha" stdDeviation={blur} result="blurred" />
            {marks > 0 ? (
              <>
                <feTurbulence type="fractalNoise" baseFrequency=".03 .04" numOctaves={2} seed={4} result="noise" />
                <feColorMatrix in="noise" values="0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 .55 0 0 0 0" result="fingers" />
                <feComposite in="blurred" in2="fingers" operator="arithmetic" k1={marks} k2={0.93} k3={0} k4={0} result="height" />
              </>
            ) : (
              <feOffset in="blurred" result="height" />
            )}
            <feDiffuseLighting in="height" surfaceScale={relief * puff} diffuseConstant={1.27} lightingColor={c.surface} result="lamp">
              <feDistantLight azimuth={236} elevation={54} />
            </feDiffuseLighting>
            <feComposite in="lamp" in2="SourceGraphic" operator="arithmetic" k1={0.66} k2={0} k3={0.38} k4={0} result="lit" />
            <feSpecularLighting in="height" surfaceScale={relief * 0.77 * puff} specularConstant={0.42} specularExponent={34} lightingColor={c.shine} result="shine">
              <feDistantLight azimuth={236} elevation={50} />
            </feSpecularLighting>
            <feComposite in="lit" in2="shine" operator="arithmetic" k1={0} k2={1} k3={0.8} k4={0} result="sum" />
            <feComposite in="sum" in2="SourceAlpha" operator="in" result="body" />
            <feGaussianBlur in="SourceAlpha" stdDeviation={soft} />
            <feOffset dx={dx * puff} dy={dy * puff} result="fallen" />
            <feFlood floodColor={c.ink} floodOpacity={soft > 0 ? 0.42 : 0} />
            <feComposite in2="fallen" operator="in" result="shadow" />
            <feMerge>
              <feMergeNode in="shadow" />
              <feMergeNode in="body" />
            </feMerge>
          </filter>
        ))}
      </defs>
    </svg>
  );
};

const Ball: React.FC<{readonly x: number; readonly y: number; readonly d: number; readonly colour: string}> = ({x, y, d, colour}) => (
  <div style={{position: 'absolute', left: x, top: y, width: d, height: d, borderRadius: '50%', backgroundColor: colour, filter: d > 130 ? BIG : SMALL}} />
);

/** The box you tick, which is what a demo is for. */
const Tick: React.FC<{
  readonly theme: Theme;
  readonly x: number;
  readonly y: number;
  readonly size: number;
  readonly drawn: number;
}> = ({theme, x, y, size, drawn}) => {
  const {c} = useLook(theme);
  return (
    <div style={{position: 'absolute', left: x, top: y, width: size, height: size, rotate: '-9deg'}}>
      <div style={{...fill, borderRadius: size * 0.29, backgroundColor: c.surface, filter: BIG}} />
      <svg viewBox="0 0 520 520" style={{...fill, width: '100%', height: '100%', overflow: 'visible', filter: size > 300 ? BIG : SMALL}}>
        {drawn > 0 ? (
          <path
            d="M112 280L226 388 440 96"
            fill="none"
            stroke={c.accent}
            strokeWidth={100}
            strokeLinecap="round"
            strokeLinejoin="round"
            pathLength={1}
            strokeDasharray="1 2"
            strokeDashoffset={1 - drawn}
          />
        ) : null}
      </svg>
    </div>
  );
};

const Backdrop: React.FC<BackdropProps> = ({theme, role, steady}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const {turn} = useTold();
  const roll = steady ? 0 : frame * 0.5;
  const left = turn % 2 === 1;

  if (role === 'cover') {
    return (
      <Ground colour={c.bg}>
        <Kiln theme={theme} />
        <Tick theme={theme} x={630} y={1440} size={330} drawn={1} />
        <Ball x={470} y={1630} d={130} colour={c.accent2} />
      </Ground>
    );
  }
  const [ground, hill] = role === 'end' ? [c.bg_end, c.bg] : [c.bg, c.accent2];
  return (
    <Ground colour={ground}>
      <Kiln theme={theme} />
      <div
        style={{
          position: 'absolute',
          left: role === 'hook' ? -260 : left ? -420 : -200,
          top: 1500,
          width: 1700,
          height: 1200,
          borderRadius: '50%',
          backgroundColor: hill,
          filter: SMOOTH,
        }}
      />
      {role === 'hook' ? (
        <>
          <Tick theme={theme} x={690} y={1552} size={276} drawn={easeOut((frame - 12) / 14)} />
          <Ball x={70 + roll} y={1590} d={150} colour={c.accent} />
          <Ball x={300 + roll * 1.4} y={1706} d={96} colour={c.bg} />
        </>
      ) : null}
      {role === 'proof' ? (
        <>
          <Ball x={left ? 820 - roll : 90 + roll} y={1640} d={170} colour={c.accent} />
          <Ball x={left ? 690 - roll * 1.4 : 330 + roll * 1.4} y={1744} d={92} colour={c.surface} />
        </>
      ) : null}
      {role === 'title' || role === 'end' ? (
        <>
          <Tick theme={theme} x={left ? 120 : 700} y={1560} size={250} drawn={1} />
          <Ball x={left ? 780 - roll : 130 + roll} y={1640} d={170} colour={c.accent} />
          <Ball x={left ? 660 - roll * 1.4 : 360 + roll * 1.4} y={1750} d={96} colour={c.surface} />
        </>
      ) : null}
    </Ground>
  );
};

/** Lands like dough: too wide, too tall, right. */
const squash = (since: number, amount = 0.16): string => {
  const wobble = since < 0 ? 1 : Math.exp(-since / 3.4) * Math.cos(since * 0.95);
  return `${1 + amount * wobble} ${1 - amount * wobble}`;
};

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, photo}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);

  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={() => (photo ? {backgroundColor: c.bg, borderRadius: size * 0.3, padding: `0 ${size * 0.2}px`, marginBottom: 8} : {})}
    >
      {(run, {index}) => {
        const since = delay < 0 ? frame + 3 : frame - delay - index * 2;
        return (
          <span
            style={{
              display: 'inline-block',
              color: run.accent ? c.accent : c.ink,
              filter: size > 130 && run.accent ? BIG : SMALL,
              transformOrigin: '50% 90%',
              scale: squash(since),
              visibility: since >= 0 ? 'visible' : 'hidden',
            }}
          >
            {run.text}
          </span>
        );
      }}
    </Words>
  );
};

export const clayPop: LookKit = {
  Backdrop,
  Title,
  Frame: (props) => {
    const {theme, poster} = props;
    const box = {...props.box, radius: 56};
    const {fps} = useVideoConfig();
    const {c, k} = useLook(theme);
    const ring = poster ? 26 : 32;
    const lip = 10 * k('puff');
    return (
      <Surface
        {...props}
        box={box}
        lean={-1.6}
        enter={(frame) => {
          const landed = slide(frame + 1, fps);
          return {translate: `0px ${-120 * (1 - landed)}px`, scale: squash(frame - 4, 0.05)};
        }}
        under={
          <>
            <div style={{...fill, inset: -ring, borderRadius: box.radius + ring, backgroundColor: c.accent, filter: BIG}} />
            {/* The screen is pressed into the clay. The shade stays on the rim: over the picture it would veil a mask. */}
            <div
              style={{
                ...fill,
                inset: -lip,
                borderRadius: box.radius + lip,
                boxShadow: `inset ${lip * 0.6}px ${lip * 0.8}px ${lip}px color-mix(in srgb, ${c.ink} 46%, transparent)`,
              }}
            />
          </>
        }
      />
    );
  },
  Focus: ({rect, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    return frame < 4 || frame > 48 ? null : (
      <div style={{...at({x: rect.x - 22, y: rect.y - 22, w: rect.w + 44, h: rect.h + 44}), borderRadius: 44, border: `16px solid ${c.accent2}`, filter: SMALL, scale: squash(frame - 4, 0.12)}} />
    );
  },
  Plate: ({block, theme}) => {
    const {c} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(line, since, gone) => ({
          scale: since < 0 ? '0 0' : squash(since, 0.2),
          translate: `${-1100 * gone ** 2}px 0px`,
          rotate: `${line % 2 === 0 ? -1.5 : 1}deg`,
          transformOrigin: '20% 80%',
        })}
        under={() => <div style={{...fill, borderRadius: 70, backgroundColor: c.surface, filter: SMALL}} />}
        word={(run) => ({color: run.accent ? c.accent : c.ink})}
      />
    );
  },
  Caption: (props) => {
    const {theme, item, layout} = props;
    const {c} = useLook(theme);
    return (
      <Band
        {...props}
        enter={(frame) => ({scale: squash(frame, 0.1), transformOrigin: '50% 100%'})}
        plate={() => (
          <div style={{...fill, inset: '4px -34px -2px', borderRadius: layout.lineHeight / 2, backgroundColor: c.caption_plate, filter: BIG}} />
        )}
        word={(word, {active, since}) => (
          <>
            {active ? (
              <span
                style={{
                  ...fill,
                  inset: `${item.size * 0.13}px 0 ${item.size * 0.09}px`,
                  borderRadius: item.size,
                  backgroundColor: c.caption_active_bg,
                  filter: SMALL,
                  scale: squash(since, 0.14),
                }}
              />
            ) : null}
            <span style={{position: 'relative', top: item.size * 0.05, color: active ? c.caption_active_ink : c.caption_ink}}>{word.text}</span>
          </>
        )}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    const [colour, borderRadius] =
      sticker.shape === 'burst'
        ? [c.accent2, '48% 52% 50% 50% / 55% 50% 50% 45%']
        : sticker.shape === 'tape'
          ? [c.surface, '999px']
          : [c.caption_active_bg, '46px'];
    return (
      <>
        <div style={{...fill, inset: '-6px -16px', borderRadius, backgroundColor: colour, filter: BIG}} />
        <div style={centred}>
          <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.ink}} />
        </div>
      </>
    );
  },
  stick: (since, left, overlay) => ({
    scale: left < 5 ? `${clamp((left + 5) / 10)}` : squash(since, 0.3),
    rotate: `${overlay.rotate}deg`,
  }),
  card: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.surface, color: c.ink, borderRadius: 60, filter: SMALL};
  },
  photo: (theme) => ({borderRadius: 78, border: `26px solid ${useLook(theme).c.accent}`, boxShadow: `0 26px 40px ${mix('transparent', useLook(theme).c.ink, 30)}`}),
  result: () => ({borderRadius: 30}),
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.surface, color: c.ink, borderRadius: 23};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    return frame < pill.at ? null : (
      <div style={{...at(pill.rect), scale: squash(frame - pill.at, 0.12)}}>
        <div style={{...fill, borderRadius: Math.min(pill.rect.h / 2, 86), backgroundColor: c.surface, filter: BIG}} />
        <Typed pill={pill} theme={theme} colour={c.ink} caret={c.accent} />
      </div>
    );
  },
  Outro: ({outro, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const {link} = outro;
    return (
      <>
        <div style={at(outro.rect)}>
          <Words lines={outro.lines} size={outro.size} lineHeight={outro.lineHeight} theme={theme} line={(line) => (line === 0 ? {} : {marginLeft: 'auto'})}>
            {(run, {line, index}) => {
              const since = frame - outro.at - index * 4;
              return (
                <span
                  style={{
                    display: 'inline-block',
                    color: line === 0 ? c.ink : c.accent,
                    filter: BIG,
                    rotate: `${line === 0 ? -2.5 : 2}deg`,
                    scale: squash(since, 0.24),
                    transformOrigin: '50% 90%',
                    visibility: since >= 0 ? 'visible' : 'hidden',
                  }}
                >
                  {run.text}
                </span>
              );
            }}
          </Words>
        </div>
        {link && frame >= link.at ? (
          <div style={{...at(link.rect), scale: squash(frame - link.at, 0.16)}}>
            <div style={{...fill, inset: '-4px -40px', borderRadius: 999, backgroundColor: c.accent2, filter: BIG}} />
            <div style={centred}>
              <Label lines={[link.text]} size={link.size} theme={theme} style={{color: c.ink}} />
            </div>
          </div>
        ) : null}
      </>
    );
  },
};

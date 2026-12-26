import React from 'react';
import {useCurrentFrame} from 'remotion';
import {face} from '../fonts';
import {MASK} from '../lib/mask';
import type {MotionProps, Rect, Theme} from '../props';
import {
  Band,
  COVER,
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
  easeInOut,
  easeOut,
  fill,
  mix,
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * A dark room, one window with its blinds half shut, one screen. Two hues, a
 * letterbox, and nothing that bounces: things appear because light reaches them.
 */
const halo = (colour: string, size: number): string => `0 0 ${size * 0.08}px ${mix('transparent', colour, 60)}, 0 0 ${size * 0.34}px ${mix('transparent', colour, 38)}`;

/** Light through the slats, in a slow drift: a car went by outside. */
const Blinds: React.FC<{readonly theme: Theme; readonly rect: Rect; readonly strength: number; readonly still?: boolean}> = ({theme, rect, strength, still = false}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  const {turn} = useTold();
  const drift = still ? 0 : (frame + turn * 90) * 0.55 * k('energy');
  const lit = [
    `linear-gradient(90deg, transparent ${6 + (drift % 90) * 0.05}%, ${MASK.show} ${30 + (drift % 90) * 0.06}% 60%, transparent 94%)`,
    `linear-gradient(transparent, ${MASK.show} 20% 76%, transparent)`,
  ].join(',');
  return (
    <div style={{...at(rect), opacity: k('blinds') * strength, mixBlendMode: 'screen', filter: 'blur(7px)', transform: 'skewY(-13deg)'}}>
      <div
        style={{
          ...fill,
          background: `repeating-linear-gradient(0deg, transparent 0 34px, ${c.accent} 46px 82px, transparent 94px 112px)`,
          backgroundPositionY: `${drift % 112}px`,
          maskImage: lit,
          maskComposite: 'intersect',
          WebkitMaskImage: lit,
          WebkitMaskComposite: 'source-in',
        }}
      />
    </div>
  );
};

/** A pool of the shadow hue, falling off to nothing. */
const Wall: React.FC<{readonly theme: Theme; readonly y: number; readonly lit: number}> = ({theme, y, lit}) => {
  const {c} = useLook(theme);
  return <div style={{...fill, background: `radial-gradient(90% 46% at 40% ${y}%, ${mix(c.shadow, c.mid, lit * 100)}, ${c.shadow} 46%, ${c.bg} 90%)`}} />;
};

const Backdrop: React.FC<BackdropProps> = ({theme, role, box, title, steady}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  const breath = steady ? 1 : 0.94 + 0.06 * Math.sin(frame / 23);

  if (role === 'cover') {
    return (
      <Ground colour={c.bar}>
        <div style={{...at(COVER), overflow: 'hidden', backgroundColor: c.bg}}>
          <div style={{position: 'absolute', left: -92, top: -92, width: 1080, height: 1920}}>
            <Wall theme={theme} y={62} lit={0.9} />
            <Blinds theme={theme} rect={{x: -100, y: 720, w: 1300, h: 1010}} strength={1} still />
          </div>
        </div>
      </Ground>
    );
  }
  const low = role === 'end' || role === 'title';
  const middle = title ? title.y + title.h / 2 : 860;
  return (
    <Ground colour={c.bg}>
      <Wall theme={theme} y={role === 'hook' ? 46 : low ? (middle / 1920) * 100 : 40} lit={role === 'hook' ? 1 : 0.35} />
      <Blinds
        theme={theme}
        rect={low ? {x: -100, y: middle - 420, w: 1300, h: 900} : {x: -100, y: role === 'hook' ? 240 : 60, w: 1300, h: 1120}}
        strength={(role === 'proof' ? 0.45 : low ? 0.85 : 1) * breath}
        still={steady}
      />
      {title ? (
        <div style={{position: 'absolute', left: 0, top: title.y - 90, width: 1080, height: title.h + 180, background: `radial-gradient(64% 58% at 42% 50%, ${mix('transparent', c.bg, 74)}, transparent)`}} />
      ) : null}
      {box ? (
        <div style={{...at(box), opacity: 0.4 * breath, filter: 'blur(60px)', backgroundColor: role === 'hook' ? c.accent : c.mid, translate: '0px 34px'}} />
      ) : null}
      {role === 'end' ? (
        <div style={{position: 'absolute', left: -100, top: middle, width: 1300, height: 5, filter: 'blur(2px)', opacity: 0.7, background: `linear-gradient(90deg, transparent, ${c.ink} ${30 + (steady ? 0 : frame * 0.4)}%, transparent)`}} />
      ) : null}
      <Specks colour={mix(c.bg, c.ink, 42)} amount={k('grain') * 0.7} moving={!steady} />
      <div style={{position: 'absolute', left: 0, top: 0, width: 1080, height: role === 'proof' ? Math.min(140, k('bars')) : k('bars'), backgroundColor: c.bar}} />
      <div style={{position: 'absolute', left: 0, top: 1580, width: 1080, height: 340, backgroundColor: c.bar}} />
    </Ground>
  );
};

/** In the lower bar: the reel, a thread of light, and how far it has run. */
const Footer: React.FC<{readonly theme: Theme; readonly film: MotionProps}> = ({theme, film}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const {turn, turns, project} = useTold();
  const run = 960 * clamp(frame / film.output.durationInFrames);
  return (
    <>
      <div style={{position: 'absolute', left: 60, top: 1676, width: 960, height: 2, backgroundColor: mix(c.bar, c.ink, 24)}} />
      <div style={{position: 'absolute', left: 60, top: 1674, width: run, height: 5, background: `linear-gradient(90deg, transparent, ${c.accent})`}} />
      <div style={{position: 'absolute', left: 60 + run - 90, top: 1586, width: 180, height: 180, background: `radial-gradient(closest-side, ${mix('transparent', c.accent, 55)}, transparent)`}} />
      <div style={{...face(theme, 'serif'), position: 'absolute', left: 60, top: 1706, fontSize: 60, lineHeight: '72px', whiteSpace: 'nowrap', color: mix(c.bar, c.ink, 78)}}>{project}</div>
      <div style={{...face(theme, 'label'), position: 'absolute', right: 60, top: 1708, fontSize: 46, lineHeight: '72px', letterSpacing: '0.12em', color: mix(c.bar, c.ink, 60)}}>
        {turn + 1} / {turns}
      </div>
    </>
  );
};

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, photo}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const lit = (line: number) => (delay < 0 ? 1 : easeInOut((frame - delay - line * 5) / 16));
  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={(line) => ({
        opacity: lit(line),
        filter: lit(line) < 1 ? `blur(${(1 - lit(line)) * 9}px)` : undefined,
        ...(photo ? {backgroundColor: mix('transparent', c.bg, 86), boxShadow: `0 0 30px 26px ${mix('transparent', c.bg, 86)}`} : {}),
      })}
    >
      {(run) => <span style={{color: run.accent ? c.accent : c.ink, textShadow: run.accent ? halo(c.accent, size) : `0 0 ${size * 0.2}px ${c.bg}`}}>{run.text}</span>}
    </Words>
  );
};

export const cinemaNoir: LookKit = {
  Backdrop,
  Title,
  Footer,
  /** The screen: glass that is lit from inside, and a bezel you barely see. */
  Frame: (props) => {
    const {theme, poster, opening} = props;
    const {c} = useLook(theme);
    const tint = poster ? c.accent : c.mid;
    return (
      <Surface
        {...props}
        beat={false}
        shakes={[]}
        enter={(frame) => ({opacity: opening ? 1 : 0.35 + 0.65 * easeOut((frame + 2) / 12)})}
        inner={{
          borderRadius: 14,
          backgroundImage: `radial-gradient(80% 72% at 36% 42%, ${mix(c.shadow, tint, poster ? 26 : 62)}, ${mix(c.shadow, c.bg, 30)} 82%)`,
          textShadow: `0 0 22px ${mix('transparent', c.accent, 34)}`,
        }}
        under={<div style={{...fill, inset: poster ? -24 : '-10px -24px', borderRadius: 30, backgroundColor: mix(c.bg, c.bar, 60), boxShadow: `0 0 90px ${mix('transparent', tint, 46)}, inset 0 0 0 2px ${mix(c.bg, c.ink, 12)}`}} />}
      />
    );
  },
  Focus: ({rect, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const lit = Math.min(easeInOut((frame - 6) / 14), 1 - easeInOut((frame - 48) / 12));
    return lit <= 0 ? null : (
      <div style={{position: 'absolute', left: rect.x - 18, top: rect.y - 14, width: rect.w + 36, height: rect.h + 28, borderRadius: 16, opacity: lit, boxShadow: `0 0 0 4px ${c.accent}, 0 0 60px 10px ${mix('transparent', c.accent, 60)}`}} />
    );
  },
  result: (theme) => {
    const {c} = useLook(theme);
    // Courier sits high on its line and its K fills the advance.
    return {padding: '0.08em 26px 0 10px', borderRadius: 6, boxSizing: 'border-box', boxShadow: `0 0 70px ${mix('transparent', c.accent, 52)}`, textShadow: 'none'};
  },
  Plate: ({block, theme}) => {
    const {c} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(line, since, gone) => ({
          opacity: easeInOut((since - line * 3) / 10) * (1 - gone),
          backgroundColor: c.caption_plate,
          boxShadow: `0 0 40px 20px ${c.caption_plate}`,
        })}
        word={(run) => ({color: run.accent ? c.accent : c.caption_ink, textShadow: run.accent ? halo(c.accent, block.size) : 'none'})}
      />
    );
  },
  Caption: (props) => {
    const {theme, item} = props;
    const {c} = useLook(theme);
    return (
      <Band
        {...props}
        enter={(frame) => ({opacity: 0.25 + 0.75 * easeOut((frame + 1) / 6)})}
        plate={() => <div style={{...fill, inset: '16px 0 12px', backgroundColor: c.caption_plate, boxShadow: `0 0 34px 34px ${c.caption_plate}`}} />}
        word={(word, {active}) => (
          <span style={{color: active ? c.caption_active : c.caption_ink, textShadow: active ? halo(c.caption_active, item.size) : 'none'}}>{word.text}</span>
        )}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    return (
      <div style={{...centred, backgroundColor: mix('transparent', c.bg, 88), boxShadow: `inset 0 0 0 4px ${c.accent}, 0 0 44px ${mix('transparent', c.accent, 26)}`}}>
        <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.accent}} />
      </div>
    );
  },
  stick: (since, left) => ({opacity: easeInOut((since + 1) / 10) * easeInOut(left / 8)}),
  card: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.accent, borderRadius: 6, boxShadow: `inset 0 0 0 4px ${c.accent}, 0 0 80px ${mix('transparent', c.accent, 40)}`};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: 'transparent', color: c.ink};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    return (
      <div style={{...at(pill.rect), opacity: easeInOut((frame - pill.at + 1) / 12)}}>
        <div style={{...fill, borderRadius: 12, background: `radial-gradient(90% 160% at 20% 50%, ${mix(c.shadow, c.mid, 40)}, ${c.bg})`, boxShadow: `0 0 70px ${mix('transparent', c.mid, 60)}, inset 0 0 0 2px ${mix(c.bg, c.ink, 22)}`}} />
        <Typed pill={pill} theme={theme} colour={c.accent} caret={c.accent} />
      </div>
    );
  },
  Outro: ({outro, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const {link} = outro;
    const lit = (from: number) => easeInOut((frame - from + 1) / 16);
    return (
      <>
        <div style={at(outro.rect)}>
          <Words lines={outro.lines} size={outro.size} lineHeight={outro.lineHeight} theme={theme} line={(line) => ({opacity: lit(outro.at + line * 6)})}>
            {(run) => <span style={{color: c.ink, textShadow: `0 0 ${outro.size * 0.16}px ${c.bg}, ${halo(c.ink, outro.size * 0.5)}`}}>{run.text}</span>}
          </Words>
        </div>
        {link ? (
          <div style={{...at(link.rect), opacity: lit(link.at), display: 'flex', alignItems: 'center'}}>
            <Label lines={[link.text]} size={link.size * 1.55} theme={theme} role="serif" style={{color: c.caption_ink, textShadow: `0 0 26px ${c.bg}`}} />
          </div>
        ) : null}
      </>
    );
  },
};

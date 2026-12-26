import React from 'react';
import {interpolate, useCurrentFrame} from 'remotion';
import {face} from '../fonts';
import type {LookFontRole, Rect, Theme} from '../props';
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
 * Two values and one metal. The page is cut in two, a word goes over the cut
 * and changes value there; nothing bounces, nothing is louder than the type.
 */
const HAIR = 3;
/** Where the black half of an inside page starts, under a proof or a title. */
const FOLD = 1180;

/** The cut of the opening page goes through the x-height of its last line. */
const cutOf = (title: Rect & {readonly line?: number}): number => Math.round(title.y + title.h - (title.line ?? 180) * 0.4);

const Rule: React.FC<{readonly x: number; readonly y: number; readonly w: number; readonly colour: string; readonly from?: number}> = ({x, y, w, colour, from = -99}) => {
  const frame = useCurrentFrame();
  return <div style={{position: 'absolute', left: x, top: y, width: w * easeInOut((frame - from) / 18), height: HAIR, backgroundColor: colour}} />;
};

const Folio: React.FC<{
  readonly theme: Theme;
  readonly text: string;
  readonly size?: number;
  readonly role?: LookFontRole;
  readonly style: React.CSSProperties;
}> = ({theme, text, size = 38, role = 'label', style}) => (
  <div style={{...face(theme, role), position: 'absolute', fontSize: size, lineHeight: 1, letterSpacing: role === 'label' ? '0.06em' : '-0.04em', whiteSpace: 'nowrap', ...style}}>
    {text}
  </div>
);

const Backdrop: React.FC<BackdropProps> = ({theme, role, title, steady}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  const {turn, project, label} = useTold();

  if (role === 'cover') {
    const cut = title ? cutOf(title) : 700;
    return (
      <Ground colour={c.bg}>
        <div style={{position: 'absolute', left: COVER.x, width: COVER.w, top: cut, bottom: 92, backgroundColor: c.panel}} />
      </Ground>
    );
  }
  const end = role === 'end';
  const cut = role === 'hook' && title ? cutOf(title) : FOLD;
  const [ink, metal] = end ? [c.on_panel, c.accent_on_panel] : [c.ink, c.accent];
  // The page number drifts the width of a hair stroke over a whole scene.
  const drift = steady ? 0 : interpolate(frame, [0, 180], [0, -26], {extrapolateRight: 'clamp'});

  return (
    <Ground colour={end ? c.panel : c.bg}>
      {end ? null : <div style={{position: 'absolute', left: 0, right: 0, top: cut, bottom: 0, backgroundColor: c.panel}} />}
      <Folio theme={theme} text={project} style={{left: 60, top: 82, color: ink}} />
      <Rule x={60} y={134} w={890} colour={metal} from={steady ? -99 : 0} />
      <Rule x={60} y={1600} w={turn % 2 === 1 ? 520 : 300} colour={c.accent_on_panel} from={steady ? -99 : 4} />
      {label ? <Folio theme={theme} text={label} size={34} style={{left: 60, top: 1636, color: c.on_panel}} /> : null}
      <Folio
        theme={theme}
        text={String(turn + 1)}
        role="caption_active"
        size={420}
        style={{right: 150 + drift, top: 1530, color: c.accent_on_panel}}
      />
      <Specks colour={mix(c.accent, c.grain_ink, 70)} amount={k('grain')} />
    </Ground>
  );
};

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, role, photo}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const split = (role === 'hook' || role === 'cover') && !photo;
  const last = lines.length - 1;
  const rise = (line: number) => (delay < 0 ? 1 : easeOut((frame - delay - line * 5) / 16));

  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={(line) => ({
        opacity: rise(line),
        translate: `0px ${24 * (1 - rise(line))}px`,
        ...(photo ? {backgroundColor: c.bg, padding: `0 ${size * 0.14}px`} : {}),
      })}
    >
      {(run, {line}) => {
        const crossing = split && line === last;
        const top = `calc(100% - ${Math.round(lineHeight * 0.4)}px)`;
        return (
          <span style={{position: 'relative', display: 'inline-block', color: run.accent && !crossing ? c.accent : c.ink}}>
            {crossing ? (
              <>
                <span style={{display: 'inline-block', clipPath: `polygon(-20% -40%, 120% -40%, 120% ${top}, -20% ${top})`}}>{run.text}</span>
                <span style={{position: 'absolute', left: 0, top: 0, color: c.on_panel, clipPath: `polygon(-20% ${top}, 120% ${top}, 120% 160%, -20% 160%)`}}>{run.text}</span>
              </>
            ) : (
              run.text
            )}
          </span>
        );
      }}
    </Words>
  );
};

/** A struck seal: one disc of metal, a ring and a row of beads. */
const Seal: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c} = useLook(theme);
  return (
    <>
      <div style={{...fill, inset: -14, borderRadius: '50%', backgroundColor: c.seal}} />
      <div style={{...fill, inset: -2, borderRadius: '50%', border: `2px solid ${c.seal_ink}`}} />
      <div style={{...fill, inset: 6, borderRadius: '50%', border: `5px dotted ${c.seal_ink}`}} />
    </>
  );
};

export const editorialLuxe: LookKit = {
  Backdrop,
  Title,
  Frame: (props) => {
    const {theme} = props;
    const {c} = useLook(theme);
    return (
      <Surface
        {...props}
        beat={false}
        enter={(frame) => ({translate: `0px ${70 * (1 - easeOut((frame + 1) / 20))}px`})}
        under={<div style={{...fill, boxShadow: `0 40px 60px -20px ${mix('transparent', c.shade, 45)}`}} />}
        over={<div style={{...fill, boxShadow: `inset 0 0 0 ${HAIR}px ${c.accent}`}} />}
      />
    );
  },
  Media: ({children}) => <div style={{...fill, filter: 'grayscale(1) contrast(1.1)'}}>{children}</div>,
  Focus: ({rect, theme}) => {
    const {c} = useLook(theme);
    const frame = useCurrentFrame();
    return frame > 56 ? null : <Rule x={rect.x} y={rect.y + rect.h + 8} w={rect.w} colour={c.accent} from={6} />;
  },
  Plate: ({block, theme}) => {
    const {c} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(_, since, gone) => ({
          backgroundColor: c.panel,
          marginBottom: 0,
          opacity: 1 - gone,
          clipPath: `inset(0 ${100 * (1 - easeInOut((since + 1) / 14))}% 0 0)`,
        })}
        word={(run) => ({color: run.accent ? c.accent_on_panel : c.on_panel})}
      />
    );
  },
  Caption: (props) => {
    const {theme} = props;
    const {c} = useLook(theme);
    return (
      <Band
        {...props}
        align="flex-start"
        spoken="caption_active"
        enter={(frame) => ({opacity: clamp((frame + 3) / 8), translate: `0px ${14 * (1 - easeOut((frame + 3) / 8))}px`})}
        word={(word, {active}) => <span style={{color: active ? c.caption_active : c.caption_ink}}>{word.text}</span>}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    if (sticker.shape === 'tape') {
      return (
        <div style={{...centred, backgroundColor: c.panel, boxShadow: `inset 0 0 0 ${HAIR}px ${c.accent_on_panel}`}}>
          <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.on_panel}} />
        </div>
      );
    }
    return (
      <>
        <Seal theme={theme} />
        <div style={{...centred, scale: '0.8'}}>
          <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.seal_ink}} />
        </div>
      </>
    );
  },
  stick: (since, left) => ({
    opacity: Math.min(clamp((since + 2) / 8), clamp((left + 6) / 6)),
    scale: String(1.08 - 0.08 * easeOut((since + 1) / 12)),
  }),
  card: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.panel, color: c.on_panel, borderRadius: 0, boxShadow: `inset 0 0 0 ${HAIR}px ${c.accent_on_panel}`};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.ink, borderRadius: 0};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const shown = easeOut((frame - pill.at + 2) / 12);
    return frame < pill.at ? null : (
      <div style={{...at(pill.rect), opacity: shown, translate: `0px ${18 * (1 - shown)}px`}}>
        <div style={{...fill, boxShadow: `inset 0 0 0 ${HAIR}px ${c.accent_on_panel}`}} />
        <Typed pill={pill} theme={theme} colour={c.on_panel} caret={c.accent_on_panel} />
      </div>
    );
  },
  Outro: ({outro, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const {link, rect} = outro;
    const shown = (delay: number) => easeOut((frame - outro.at - delay + 2) / 14);
    return (
      <>
        <div style={at(rect)}>
          <Words
            lines={outro.lines}
            size={outro.size}
            lineHeight={outro.lineHeight}
            theme={theme}
            line={(line) => ({
              marginLeft: line === 0 ? 0 : 'auto',
              opacity: shown(line * 7),
              translate: `0px ${(line === 0 ? 0 : -outro.lineHeight * 0.06) + 26 * (1 - shown(line * 7))}px`,
            })}
          >
            {(run, {line}) => <span style={{color: line === 0 ? c.on_panel : c.accent_on_panel}}>{run.text}</span>}
          </Words>
        </div>
        {link ? <Rule x={84} y={link.rect.y - 26} w={822} colour={c.accent_on_panel} from={link.at - 6} /> : null}
        {link && frame >= link.at ? (
          <div style={{...at(link.rect), display: 'flex', alignItems: 'center', opacity: shown(link.at - outro.at)}}>
            <Label lines={[link.text]} size={link.size * 1.25} theme={theme} role="caption_active" style={{color: c.on_panel}} />
          </div>
        ) : null}
      </>
    );
  },
};

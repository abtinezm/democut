import React from 'react';
import {useCurrentFrame} from 'remotion';
import {face} from '../fonts';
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
  fill,
  toneAt,
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * One family, one accent, a grid and a figure. Nothing leans, nothing casts a
 * shadow, nothing eases: things are there or they are not.
 */
const RULE = 12;

/** A figure the demo really shows, set until it no longer fits. */
const Numeral: React.FC<{
  readonly theme: Theme;
  readonly colour: string;
  readonly size: number;
  readonly style: React.CSSProperties;
}> = ({theme, colour, size, style}) => {
  const {k} = useLook(theme);
  const {number} = useTold();
  return (
    <div
      style={{
        ...face(theme, 'display'),
        position: 'absolute',
        fontSize: size * k('numeral') * (number.length > 2 ? 0.72 : 1),
        lineHeight: 0.72,
        letterSpacing: '-0.06em',
        whiteSpace: 'pre',
        color: colour,
        ...style,
      }}
    >
      {number}
    </div>
  );
};

/** The running head of the page: its number, the subject, and what is shown. */
const Head: React.FC<{readonly theme: Theme; readonly colour: string}> = ({theme, colour}) => {
  const {turn, project} = useTold();
  return (
    <>
      <div style={{position: 'absolute', left: 60, right: 0, top: 58, height: RULE, backgroundColor: colour}} />
      {[String(turn + 1), project].map((text, index) => (
        <div
          // eslint-disable-next-line react/no-array-index-key
          key={index}
          style={{...face(theme, 'label'), position: 'absolute', left: index === 0 ? 60 : 208, top: 84, fontSize: 46, lineHeight: 1, letterSpacing: '-0.03em', whiteSpace: 'pre', color: colour}}
        >
          {text}
        </div>
      ))}
    </>
  );
};

const Backdrop: React.FC<BackdropProps> = ({theme, role, title, box}) => {
  const {c, choice} = useLook(theme);
  const {label, project} = useTold();
  // On the black page the foot is the accent, and the figure steps out of it.
  const figure = choice('base') === 'noir' ? c.on_accent : c.accent;
  const footer = <div style={{position: 'absolute', left: 0, right: 0, top: 1560, bottom: 0, backgroundColor: c.footer}} />;

  if (role === 'end') {
    return (
      <Ground colour={c.accent}>
        <Head theme={theme} colour={c.on_accent} />
      </Ground>
    );
  }
  if (role === 'cover') {
    const top = title ? title.y + title.h + 34 : 900;
    return (
      <Ground colour={c.bg}>
        <div style={{position: 'absolute', left: 92, width: 896, top, height: RULE, backgroundColor: c.rule}} />
        <div style={{position: 'absolute', left: 92, width: 896, top: box ? box.y + 90 : 1000, bottom: 92, backgroundColor: c.accent}} />
      </Ground>
    );
  }
  if (role === 'hook') {
    // The figure starts under the title: nothing runs through a line of type.
    const top = title ? title.y + title.h + 26 : 96;
    return (
      <Ground colour={c.bg}>
        {footer}
        <div style={{position: 'absolute', left: 0, right: 0, top, height: 1400 - top, overflow: 'hidden'}}>
          <Numeral theme={theme} colour={c.accent} size={1240} style={{right: -150, top: 0}} />
        </div>
        <div style={{position: 'absolute', left: 40, right: 0, top: 1400, height: 8, backgroundColor: c.rule}} />
      </Ground>
    );
  }
  if (role === 'title') {
    return (
      <Ground colour={c.bg}>
        <Head theme={theme} colour={c.rule} />
        {footer}
        <Numeral theme={theme} colour={figure} size={760} style={{left: 40, bottom: -150}} />
      </Ground>
    );
  }
  return (
    <Ground colour={c.bg}>
      <Head theme={theme} colour={c.rule} />
      {footer}
      <div style={{position: 'absolute', left: 950, right: 0, top: 150, height: 1250, backgroundColor: c.accent, overflow: 'hidden'}}>
        <div
          style={{
            ...face(theme, 'display'),
            position: 'absolute',
            left: 8,
            bottom: 26,
            fontSize: 104,
            lineHeight: '114px',
            letterSpacing: '-0.045em',
            whiteSpace: 'pre',
            writingMode: 'vertical-rl',
            rotate: '180deg',
            color: c.on_accent,
          }}
        >
          {label || project}
        </div>
      </div>
      <div style={{position: 'absolute', left: 40, right: 0, top: 1400, height: 8, backgroundColor: c.rule}} />
      <Numeral theme={theme} colour={figure} size={560} style={{left: 34, bottom: -110}} />
    </Ground>
  );
};

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, role, photo}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const [ink, word] = role === 'end' ? [c.on_accent, c.on_accent] : [c.ink, role === 'hook' ? c.ink : c.caption_active];

  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={(line) => ({
        visibility: frame >= delay + line * 4 ? 'visible' : 'hidden',
        ...(photo ? {backgroundColor: c.bg, padding: `0 ${size * 0.1}px`} : {}),
      })}
    >
      {(run) => (
        <span
          style={{
            color: run.accent ? word : ink,
            // The one word that matters is ruled off, the way a table is.
            boxShadow: run.accent && role !== 'title' ? `inset 0 ${-size * 0.075}px 0 0 ${role === 'end' ? c.on_accent : c.ink}` : undefined,
          }}
        >
          {run.text}
        </span>
      )}
    </Words>
  );
};

export const swissBrutal: LookKit = {
  Backdrop,
  Title,
  Frame: (props) => {
    const {theme, poster} = props;
    const {c} = useLook(theme);
    return (
      <Surface
        {...props}
        enter={(frame) => ({clipPath: `inset(0 0 ${100 - clamp((frame + 1) / 6) * 100}% 0)`})}
        over={poster ? <div style={{...fill, boxShadow: `inset 0 0 0 ${RULE}px ${c.rule}`}} /> : null}
      />
    );
  },
  Media: ({theme, children}) => {
    const {choice} = useLook(theme);
    return choice('proof') === 'gris' ? (
      <div style={{...fill, filter: 'grayscale(1) contrast(1.15)'}}>{children}</div>
    ) : (
      <>{children}</>
    );
  },
  Focus: ({rect, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    return frame < 6 || frame > 46 ? null : (
      <div style={{position: 'absolute', left: rect.x - 26, top: rect.y - 8, width: 16, height: (rect.h + 16) * clamp((frame - 5) / 5), backgroundColor: c.accent}} />
    );
  },
  Plate: ({block, theme}) => {
    const {c} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(_, since, gone) => ({backgroundColor: c.accent, marginBottom: 0, visibility: since >= 0 && gone === 0 ? 'visible' : 'hidden'})}
        word={() => ({color: c.on_accent})}
      />
    );
  },
  Caption: (props) => {
    const {theme, item} = props;
    const frame = useCurrentFrame();
    const {ground, ink, word: coloured} = theme.tones[toneAt(item, frame)];
    return (
      <Band
        {...props}
        align="flex-start"
        plate={() => <div style={{...fill, top: 6, backgroundColor: ground}} />}
        word={(word, {active}) => (
          <span
            style={{
              color: active ? coloured : ink,
              boxShadow: active && coloured === ink ? `inset 0 ${-item.size * 0.09}px 0 0 ${ink}` : undefined,
            }}
          >
            {word.text}
          </span>
        )}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    const plain = sticker.shape === 'tape';
    return (
      <div style={{...centred, backgroundColor: plain ? c.ink : c.accent}}>
        <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: plain ? c.bg : c.on_accent}} />
      </div>
    );
  },
  stick: (since, left) => ({clipPath: `inset(0 ${100 - clamp(Math.min((since + 1) / 4, (left + 5) / 5)) * 100}% 0 0)`}),
  card: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.accent, color: c.on_accent, borderRadius: 0, boxShadow: 'none'};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.ink, borderRadius: 0};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c, choice} = useLook(theme);
    return frame < pill.at ? null : (
      <div style={{...at(pill.rect), backgroundColor: choice('base') === 'noir' ? c.bg : c.footer, clipPath: `inset(0 ${100 - clamp((frame - pill.at + 1) / 5) * 100}% 0 0)`}}>
        <Typed pill={pill} theme={theme} colour={c.on_accent} caret={c.accent} />
      </div>
    );
  },
  Outro: ({outro, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const {link, rect} = outro;
    const wide = (delay: number) => clamp((frame - outro.at - delay + 1) / 5);
    return (
      <>
        <div style={at(rect)}>
          <Words
            lines={outro.lines}
            size={outro.size}
            lineHeight={outro.lineHeight}
            theme={theme}
            line={(line) => ({visibility: frame >= outro.at + line * 4 ? 'visible' : 'hidden', marginLeft: line === 0 ? -outro.size * 0.04 : 'auto'})}
          >
            {(run) => <span style={{color: c.on_accent}}>{run.text}</span>}
          </Words>
        </div>
        <div style={{position: 'absolute', left: 208, width: 872 * wide(2), top: rect.y - 34, height: RULE, backgroundColor: c.on_accent}} />
        <div style={{position: 'absolute', left: 60, width: 1020 * wide(6), top: rect.y + rect.h + 24, height: RULE, backgroundColor: c.on_accent}} />
        {link && frame >= link.at ? (
          <div style={{...at(link.rect), display: 'flex', alignItems: 'center', columnGap: 26}}>
            <Label lines={[link.text]} size={link.size * 1.1} theme={theme} style={{color: c.on_accent}} />
            <svg width={link.size * 0.8} height={link.size} viewBox="0 0 104 124" style={{overflow: 'visible', flexShrink: 0}}>
              <path d="M52 0V108M4 62l48 48 48-48" fill="none" stroke={c.on_accent} strokeWidth={20} />
            </svg>
          </div>
        ) : null}
      </>
    );
  },
};

import React from 'react';
import {useCurrentFrame} from 'remotion';
import {face} from '../fonts';
import type {MotionProps, Theme} from '../props';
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
  easeOut,
  fill,
  mix,
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * A news channel at the top of the hour: slabs cut at twelve degrees, one red
 * band, a ticker that never stops. The news is only what the demo printed.
 */
const SLANT = 'skewX(-12deg)';

/** Everything on this channel arrives in five frames, from the left. */
const wipe = (since: number, length = 5): number => easeOut((since + 1) / length);

const Slab: React.FC<{readonly colour: string; readonly style: React.CSSProperties}> = ({colour, style}) => (
  <div style={{position: 'absolute', transform: SLANT, backgroundColor: colour, ...style}} />
);

/** The film's own output, blown up behind the studio like a video wall. */
const Wall: React.FC<{readonly theme: Theme; readonly strength: number; readonly still: boolean}> = ({theme, strength, still}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const {facts, project} = useTold();
  const said = facts.length > 0 ? facts : [project];
  return (
    <div style={{...fill, opacity: strength, transform: 'rotate(-12deg)', transformOrigin: '30% 40%'}}>
      {Array.from({length: 13}, (_, row) => (
        <div
          key={row}
          style={{
            ...face(theme, 'mono'),
            position: 'absolute',
            left: -420 - (row % 3) * 130 + (still ? 0 : frame * (row % 2 === 0 ? 0.7 : -0.7)),
            top: -260 + row * 205,
            fontSize: 150,
            whiteSpace: 'pre',
            color: c.ink,
          }}
        >
          {Array.from({length: 4}, (__, index) => said[(row + index) % said.length]).join('   ')}
        </div>
      ))}
    </div>
  );
};

/** The channel's corner: what it is, and who it is about. */
const Bug: React.FC<{readonly theme: Theme; readonly top: number}> = ({theme, top}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const {project} = useTold();
  const text: React.CSSProperties = {...face(theme, 'text'), fontSize: 46, lineHeight: '78px', padding: '0 26px', whiteSpace: 'nowrap', textTransform: 'uppercase'};
  return (
    <div style={{position: 'absolute', left: 60, top, height: 78, display: 'flex'}}>
      <div style={{...text, display: 'flex', alignItems: 'center', gap: 18, backgroundColor: c.accent, color: c.on_accent}}>
        <div style={{width: 24, height: 24, borderRadius: 12, backgroundColor: c.on_accent, opacity: frame % 30 < 20 ? 1 : 0.25}} />
        Flash
      </div>
      <div style={{...text, backgroundColor: c.strip, color: c.on_strip}}>{project}</div>
    </div>
  );
};

const Backdrop: React.FC<BackdropProps> = ({theme, role, box, steady}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  const {turn} = useTold();
  const wide = 180 * k('urgency');
  const swept = steady || role === 'cover' ? 1 : wipe(frame, 9);
  const drift = steady ? 0 : Math.sin((frame + turn * 40) / 38) * 14;

  if (role === 'cover') {
    return (
      <Ground colour={c.bg}>
        <div style={{...at(COVER), overflow: 'hidden'}}>
          <Slab colour={c.surface} style={{left: -240, top: -20, width: 520, height: 1800}} />
          <Slab colour={c.accent} style={{left: 640, top: -20, width: wide, height: 1800}} />
          <Slab colour={c.strip} style={{left: 676 + wide, top: -20, width: 46, height: 1800}} />
        </div>
      </Ground>
    );
  }
  if (role === 'end' || role === 'title') {
    const away = (1 - swept) * 1400;
    return (
      <Ground colour={c.bg}>
        <Slab colour={c.surface} style={{left: -300 - away * 0.6, top: -20, width: 560, height: 1980}} />
        <Slab colour={c.accent} style={{left: 740 + away + drift, top: -20, width: wide, height: 1980}} />
        <Slab colour={c.strip} style={{left: 780 + wide + away * 1.3 + drift * 1.6, top: -20, width: 50, height: 1980}} />
        <Bug theme={theme} top={56} />
      </Ground>
    );
  }
  return (
    <Ground colour={c.bg}>
      <Wall theme={theme} strength={role === 'hook' ? 0.17 : 0.1} still={steady} />
      <div style={{...fill, background: `linear-gradient(transparent 45%, ${mix(c.bg, c.shade, 45)} 100%)`}} />
      {role === 'proof' && box ? (
        <Slab colour={c.accent} style={{left: box.x + box.w - 90 + (1 - swept) * 500, top: box.y + 60, width: 60 + 170 * k('urgency'), height: box.h - 150}} />
      ) : null}
      <Bug theme={theme} top={44} />
    </Ground>
  );
};

/** Product facts, and nothing but, at a pace the thumb can still read. */
const Footer: React.FC<{readonly theme: Theme; readonly film: MotionProps}> = ({theme, film}) => {
  const frame = useCurrentFrame();
  const {c, k, choice} = useLook(theme);
  const {facts, project, turn, turns} = useTold();
  const done = frame / film.output.durationInFrames;
  const text: React.CSSProperties = {...face(theme, 'text'), fontSize: 52, lineHeight: '96px', whiteSpace: 'pre'};
  const said = facts.length > 0 ? facts : [project];
  return choice('ticker') === 'non' ? null : (
    <>
      <div style={{position: 'absolute', left: 0, top: 1612, width: 1080, height: 96, overflow: 'hidden', backgroundColor: c.strip}}>
        <div style={{...text, position: 'absolute', left: 280 - frame * 3.2 * k('urgency'), color: c.on_strip, display: 'flex', alignItems: 'center'}}>
          {Array.from({length: Math.max(3, Math.ceil(48 / said.length))}, (_, loop) =>
            said.map((fact) => (
              <React.Fragment key={`${loop}-${fact}`}>
                {fact}
                <span style={{width: 18, height: 18, margin: '0 30px', transform: SLANT, backgroundColor: c.accent, flex: 'none'}} />
              </React.Fragment>
            )),
          )}
        </div>
        <Slab colour={c.accent} style={{left: -40, top: 0, width: 270, height: 96}} />
        <div style={{...text, position: 'absolute', left: 60, color: c.on_accent}}>
          {turn + 1}/{turns}
        </div>
      </div>
      <div style={{position: 'absolute', left: 0, top: 1708, width: 1080, height: 12, backgroundColor: mix(c.surface, c.ink, 12)}}>
        <div style={{width: 1080 * done, height: 12, backgroundColor: c.accent}} />
      </div>
    </>
  );
};

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, role, photo}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={(line) => {
        const landed = wipe(frame - delay - line * 3);
        return {
          clipPath: landed < 1 ? `inset(-20% ${100 * (1 - landed)}% -20% -100%)` : undefined,
          ...(photo && !lines[line].some((run) => run.accent) ? {backgroundColor: c.caption_plate, boxShadow: `${-size * 0.16}px 0 0 ${c.caption_plate}, ${size * 0.16}px 0 0 ${c.caption_plate}`} : {}),
        };
      }}
    >
      {(run, {line}) => {
        const row = lines[line];
        const first = row[0] === run;
        const final = row[row.length - 1] === run;
        return run.accent ? (
          <>
            <Slab colour={c.accent} style={{left: first && role !== 'cover' ? -420 : -size * 0.12, right: -size * 0.16, top: size * 0.0, bottom: size * 0.02}} />
            {final && role !== 'cover' ? <Slab colour={c.strip} style={{right: -size * (0.24 + 0.2 * k('urgency')), width: size * 0.2 * k('urgency'), top: 0, bottom: size * 0.02}} /> : null}
            <span style={{position: 'relative', color: c.on_accent}}>{run.text}</span>
          </>
        ) : (
          <span style={{position: 'relative', color: photo ? c.caption_ink : c.ink}}>{run.text}</span>
        );
      }}
    </Words>
  );
};

export const breakingNews: LookKit = {
  Backdrop,
  Title,
  Footer,
  Frame: (props) => {
    const {theme, poster} = props;
    const {c} = useLook(theme);
    return (
      <Surface
        {...props}
        enter={(frame) => {
          const landed = wipe(frame, 7);
          return {translate: `${-1100 * (1 - landed)}px 0px`};
        }}
        under={
          <>
            {poster ? <Slab colour={c.accent} style={{right: -46, width: 200, top: 26, bottom: -26}} /> : null}
            <div style={{...fill, inset: -10, backgroundColor: c.strip, boxShadow: `0 26px 60px ${mix('transparent', c.shade, 45)}`}} />
          </>
        }
      />
    );
  },
  Focus: ({rect, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const drawn = wipe(frame - 5, 6);
    return frame < 5 || frame > 52 ? null : (
      <div style={{position: 'absolute', left: rect.x - 18, top: rect.y - 14, width: rect.w + 36, height: rect.h + 28, boxShadow: `0 0 0 10px ${c.accent}`, clipPath: `inset(-12px ${100 * (1 - drawn)}% -12px -12px)`}} />
    );
  },
  Plate: ({block, theme}) => {
    const {c} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(line, since, gone) => ({
          clipPath: `inset(-10% ${100 * (1 - wipe(since - line * 2))}% -10% -20%)`,
          translate: `${-1150 * gone ** 2}px 0px`,
        })}
        under={() => <Slab colour={c.caption_plate} style={{inset: '0 -10px'}} />}
        word={(run) => ({color: run.accent ? c.accent : c.caption_ink})}
      />
    );
  },
  /** The lower third: edge to edge, and the red slab is the word being said. */
  Caption: (props) => {
    const {theme, layout, item, column} = props;
    const {c} = useLook(theme);
    return (
      <>
        <div style={{position: 'absolute', left: 0, width: 1080, top: layout.top - 2, height: layout.lineHeight + 30, backgroundColor: c.caption_plate}} />
        <div style={{position: 'absolute', left: 0, width: 24, top: layout.top - 2, height: layout.lineHeight + 30, backgroundColor: c.accent}} />
        <Band
          {...props}
          column={{...column, x: 60}}
          layout={{...layout, top: layout.top + 13}}
          align="flex-start"
          enter={(frame) => ({clipPath: `inset(-20% ${100 * (1 - wipe(frame, 4))}% -20% -10%)`})}
          word={(word, {active, since}) => (
            <>
              {active ? <Slab colour={c.caption_active_bg} style={{inset: `-8px -4px ${layout.lineHeight * 0.02}px`, clipPath: `inset(0 ${100 * (1 - wipe(since))}% 0 0)`}} /> : null}
              <span style={{position: 'relative', color: active ? c.caption_active_ink : c.caption_ink, fontSize: item.size}}>{word.text}</span>
            </>
          )}
        />
      </>
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    return (
      <>
        <Slab colour={c.strip} style={{inset: 0, translate: '-14px 14px'}} />
        <Slab colour={c.accent} style={{inset: 0}} />
        <div style={centred}>
          <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.on_accent}} />
        </div>
      </>
    );
  },
  stick: (since, left) => ({
    clipPath: `inset(-30% ${100 * (1 - wipe(since) * wipe(left))}% -30% -30%)`,
    translate: `${-60 * (1 - wipe(since, 7))}px 0px`,
  }),
  card: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.accent, color: c.on_accent, borderRadius: 0, boxShadow: `-18px 18px 0 ${c.strip}`};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.ink};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    return frame < pill.at ? null : (
      <div style={{...at(pill.rect), clipPath: `inset(0 ${100 * (1 - wipe(frame - pill.at, 7))}% 0 -20%)`}}>
        <div style={{...fill, backgroundColor: mix(c.bg, c.shade, 40), boxShadow: `inset 14px 0 0 ${c.accent}`}} />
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
          <Words
            lines={outro.lines}
            size={outro.size}
            lineHeight={outro.lineHeight}
            theme={theme}
            line={(line) => ({clipPath: `inset(-20% ${100 * (1 - wipe(frame - outro.at - line * 4, 6))}% -20% -20%)`})}
          >
            {(run) => <span style={{color: c.ink}}>{run.text}</span>}
          </Words>
        </div>
        {link && frame >= link.at ? (
          <div style={{position: 'absolute', left: 0, top: link.rect.y - 8, width: 1080 * wipe(frame - link.at, 7), height: link.rect.h + 16, overflow: 'hidden', backgroundColor: c.strip}}>
            <div style={{position: 'absolute', left: link.rect.x, top: 8, width: link.rect.w, height: link.rect.h, display: 'flex', alignItems: 'center'}}>
              <Label lines={[link.text]} size={link.size * 1.35} theme={theme} style={{color: c.on_strip}} />
            </div>
          </div>
        ) : null}
      </>
    );
  },
};

import React, {useMemo} from 'react';
import {useCurrentFrame} from 'remotion';
import {face} from '../fonts';
import type {MotionProps, Theme} from '../props';
import {
  Art,
  Band,
  COVER,
  Dots,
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
  noise,
  stepped,
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * A double page in black, white and one ink. Panels are cut on the diagonal,
 * every hit has its speed lines, and only what was clicked gets the colour.
 */
type Spot = readonly [number, number];

const wedges = (centre: Spot, inner: number, count: number, seed: number, width: number): string => {
  const parts: string[] = [];
  for (let i = 0; i < count; i += 1) {
    const turn = ((i + noise(seed + i) * 0.8) / count) * Math.PI * 2;
    const from = inner * (0.86 + noise(seed * 3 + i * 7) * 0.62);
    const half = (0.18 + noise(seed * 5 + i) * 0.82) * width;
    const point = (radius: number, angle: number) => `${(centre[0] + Math.cos(angle) * radius).toFixed(0)} ${(centre[1] + Math.sin(angle) * radius).toFixed(0)}`;
    parts.push(`M${point(from, turn)}L${point(2300, turn - half)}L${point(2300, turn + half)}Z`);
  }
  return parts.join('');
};

/** Speed lines: three drawings, held three frames each, as on the page. */
const Focus: React.FC<{readonly centre: Spot; readonly inner: number; readonly colour: string; readonly still?: boolean; readonly count?: number; readonly width?: number}> = ({centre, inner, colour, still = false, count = 104, width = 0.017}) => {
  const frame = useCurrentFrame();
  const [x, y] = centre;
  const drawings = useMemo(() => [11, 47, 83].map((seed) => wedges([x, y], inner, count, seed, width)), [x, y, inner, count, width]);
  return <path d={drawings[still ? 0 : Math.floor(frame / 3) % 3]} fill={colour} />;
};

/** Letters with a black contour and a white one outside it. */
const Inked: React.FC<{readonly text: string; readonly size: number; readonly colour: string; readonly ink: string; readonly halo?: string}> = ({text, size, colour, ink, halo}) => {
  const stroke = (width: number, tint: string): React.CSSProperties => ({WebkitTextStroke: `${size * width}px ${tint}`, paintOrder: 'stroke fill', strokeLinejoin: 'round'});
  return (
    <span style={{position: 'relative', display: 'inline-block'}}>
      {halo ? <span style={{...fill, ...stroke(0.2, halo), color: halo}}>{text}</span> : null}
      <span style={{position: 'relative', ...stroke(0.11, ink), color: colour}}>{text}</span>
    </span>
  );
};

/** A hit: too big for two frames, then exactly there. */
const slam = (since: number): number => (since < 0 ? 0 : [1.55, 1.18, 0.95, 1.02][since] ?? 1);

const HITS = ['ドン', 'カチッ', 'バン', 'ピッ'];

/** The sound of the page, down the margin, drawn like the rest of it. */
const Kata: React.FC<{readonly text: string; readonly theme: Theme; readonly x: number; readonly y: number; readonly size: number; readonly since: number}> = ({text, theme, x, y, size, since}) => {
  const {c} = useLook(theme);
  return since < 0 ? null : (
    <div style={{...face(theme, 'display'), position: 'absolute', left: x, top: y, fontSize: size, lineHeight: 0.9, whiteSpace: 'nowrap', rotate: '-7deg', scale: String(slam(since))}}>
      <Inked text={text} size={size} colour={c.bg} ink={c.ink} />
    </div>
  );
};

const Backdrop: React.FC<BackdropProps> = ({theme, role, title, steady}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  const {turn} = useTold();
  const pitch = k('tone_size');
  const tone = (name: string, y: number, h: number, cover: (u: number, v: number) => number) => (
    <Dots rect={{x: 0, y, w: 1080, h}} pitch={pitch} angle={45} colour={c.tone} screen={name} cover={cover} />
  );

  if (role === 'cover') {
    const middle: Spot = [COVER.w / 2, 1220];
    return (
      <Ground colour={c.accent}>
        <svg width={COVER.w} height={COVER.h} style={{position: 'absolute', left: COVER.x, top: COVER.y, overflow: 'hidden'}}>
          <Focus centre={middle} inner={520} colour={c.on_accent} still />
        </svg>
      </Ground>
    );
  }
  if (role === 'end') {
    return (
      <Ground colour={c.accent}>
        <Art>
          <Focus centre={[480, 640]} inner={560} colour={c.on_accent} still={steady} />
          <path d="M-20 1172L1100 1012V1940H-20Z" fill={c.bg} stroke={c.ink} strokeWidth={14} />
        </Art>
        {tone('foot', 1560, 360, (_, v) => v ** 1.2 * 0.8)}
      </Ground>
    );
  }
  if (role === 'title' && title) {
    const foot = title.y + title.h + 90;
    return (
      <Ground colour={c.bg}>
        <Art>
          <path d={`M-20 -20H1100V${foot - 70}L-20 ${foot + 60}Z`} fill={c.accent} />
          <svg width={1080} height={1920}>
            <clipPath id="manga-panel">
              <path d={`M-20 -20H1100V${foot - 70}L-20 ${foot + 60}Z`} />
            </clipPath>
            <g clipPath="url(#manga-panel)">
              <Focus centre={[500, title.y + title.h / 2]} inner={560} colour={c.on_accent} still={steady} />
            </g>
          </svg>
          <path d={`M-20 ${foot + 60}L1100 ${foot - 70}`} stroke={c.ink} strokeWidth={14} />
          <path d={`M-20 ${foot + 104}L1100 ${foot - 26}`} stroke={c.ink} strokeWidth={14} />
        </Art>
        {tone('title', foot + 160, 1920 - foot - 160, (_, v) => v * 0.75)}
        <Kata text={HITS[(turn + 2) % 4]} theme={theme} x={520} y={foot + 150} size={250} since={steady ? 9 : frame - 6} />
      </Ground>
    );
  }
  const hit = HITS[turn % 4];
  return (
    <Ground colour={c.bg}>
      {tone('head', 0, role === 'hook' ? 980 : 520, (_, v) => 0.74 * (1 - v) ** 1.3)}
      <Art>
        <path d={role === 'hook' ? 'M-20 900L1100 770V1940H-20Z' : 'M-20 1330L1100 1180V1940H-20Z'} fill={c.bg} stroke={c.ink} strokeWidth={14} />
        <svg width={1080} height={1920}>
          <clipPath id="manga-lines">
            <path d={role === 'hook' ? 'M-20 907L1100 777V1940H-20Z' : 'M-20 1337L1100 1187V1940H-20Z'} />
          </clipPath>
          <g clipPath="url(#manga-lines)">
            <Focus centre={[500, role === 'hook' ? 1290 : 1360]} inner={role === 'hook' ? 500 : 430} colour={c.ink} still={steady} width={0.022} />
          </g>
        </svg>
      </Art>
      <Kata text={hit} theme={theme} x={hit.length > 2 ? 560 : 640} y={1650} size={hit.length > 2 ? 150 : 200} since={steady ? 9 : frame - 8} />
    </Ground>
  );
};

/** Pages turned so far, in the gutter. */
const Footer: React.FC<{readonly theme: Theme; readonly film: MotionProps}> = ({theme, film}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const {turn, turns} = useTold();
  const share = clamp(frame / film.output.durationInFrames);
  return (
    <div style={{position: 'absolute', left: 60, top: 1742, width: 270, height: 92, backgroundColor: c.bg, boxShadow: `0 0 0 10px ${c.ink}`, transform: 'skewX(-10deg)'}}>
      <div style={{position: 'absolute', left: 0, top: 0, bottom: 0, width: 270 * share, backgroundColor: c.accent}} />
      <div style={{...centred, transform: 'skewX(10deg)'}}>
        <Label lines={[`P. ${turn + 1}/${turns}`]} size={66} theme={theme} style={{color: c.ink}} />
      </div>
    </div>
  );
};

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, role, photo}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const boxed = role === 'hook' || role === 'cover' || photo;
  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={() => ({rotate: '-3deg', transformOrigin: '30% 50%'})}
    >
      {(run, {line, index}) => {
        const since = frame - delay - index * 3;
        const row = lines[line];
        const [first, final] = [row[0] === run, row[row.length - 1] === run];
        const rim = Math.max(8, size * 0.07);
        return run.accent ? (
          <span style={{display: 'inline-block', scale: String(slam(since)), transform: 'skewX(-8deg)'}}>
            <Inked text={run.text} size={size} colour={role === 'hook' || photo ? c.accent : c.paper} ink={c.on_accent} halo={c.paper} />
          </span>
        ) : (
          <span style={{visibility: since >= 0 ? 'visible' : 'hidden'}}>
            {boxed ? (
              <span
                style={{
                  ...fill,
                  inset: `${lineHeight * 0.05}px ${final ? -size * 0.16 : -size * 0.3}px ${lineHeight * 0.03}px ${first ? -size * (role === 'cover' ? 0.16 : 1) : -size * 0.3}px`,
                  backgroundColor: c.bg,
                  borderStyle: 'solid',
                  borderColor: c.ink,
                  borderWidth: `${rim}px ${final ? rim : 0}px ${rim}px ${first ? rim : 0}px`,
                }}
              />
            ) : null}
            <span style={{position: 'relative', color: boxed ? c.ink : c.on_accent}}>{run.text}</span>
          </span>
        );
      }}
    </Words>
  );
};

/** A bubble whose tail points at the panel that is talking. */
const Bubble: React.FC<{readonly theme: Theme; readonly h: number}> = ({theme, h}) => {
  const {c} = useLook(theme);
  const rim: React.CSSProperties = {position: 'absolute', border: `10px solid ${c.caption_ink}`, backgroundColor: c.caption_plate};
  return (
    <>
      <div style={{...rim, inset: '2px -34px -6px', borderRadius: h}} />
      <svg width={90} height={70} style={{position: 'absolute', left: '22%', top: h - 12, overflow: 'visible'}}>
        <path d="M0 4L16 66 74 4" fill={c.caption_plate} stroke={c.caption_ink} strokeWidth={10} strokeLinejoin="round" />
        <path d="M-6 -4H82" stroke={c.caption_plate} strokeWidth={16} />
      </svg>
    </>
  );
};

const BURST = (points: number, dip: number): string =>
  `polygon(${Array.from({length: points * 2}, (_, i) => {
    const turn = (i / (points * 2)) * Math.PI * 2 - Math.PI / 2;
    const reach = i % 2 === 0 ? 50 - noise(i) * 5 : 50 * dip;
    return `${(50 + Math.cos(turn) * reach).toFixed(1)}% ${(50 + Math.sin(turn) * reach).toFixed(1)}%`;
  }).join(',')})`;

export const manga: LookKit = {
  Backdrop,
  Title,
  Footer,
  Frame: (props) => {
    const {theme, poster} = props;
    const {c} = useLook(theme);
    return (
      <Surface
        {...props}
        lean={-1.6}
        enter={(frame) => ({scale: String([1.16, 1.05, 0.985][frame] ?? 1), translate: `0px ${[-60, -18, 4][frame] ?? 0}px`})}
        under={
          <>
            {poster ? null : <div style={{...fill, inset: '-12px -44px -12px -12px', clipPath: 'polygon(90% 0, 100% 3%, 100% 100%, 90% 100%)', backgroundColor: c.ink}} />}
            <div style={{...fill, inset: -22, backgroundColor: c.ink}} />
            <div style={{...fill, inset: -14, backgroundColor: c.caption_ink}} />
          </>
        }
      />
    );
  },
  /** Printed grey, like everything else on the page. */
  Media: ({children}) => <div style={{...fill, filter: 'grayscale(1) contrast(1.2)'}}>{children}</div>,
  Focus: ({rect, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const since = frame - 5;
    const box: React.CSSProperties = {position: 'absolute', left: rect.x - 16, top: rect.y - 12, width: rect.w + 32, height: rect.h + 24, borderRadius: 20, scale: String(slam(since))};
    // The scale makes a group of its element: the blend has to sit on that same element,
    // or the ink multiplies with nothing and hides the picture.
    return since < 0 || since > 46 ? null : (
      <>
        <div style={{...box, backgroundColor: c.accent, mixBlendMode: 'multiply'}} />
        <div style={{...box, boxShadow: `0 0 0 10px ${c.on_accent}`}} />
      </>
    );
  },
  Plate: ({block, theme}) => {
    const {c} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(line, since, gone) => ({
          backgroundColor: line % 2 === 0 ? c.caption_plate : c.caption_ink,
          boxShadow: `0 0 0 10px ${c.caption_ink}`,
          rotate: '-2deg',
          scale: String(slam(since - line * 2)),
          translate: `${-1150 * gone ** 2}px 0px`,
        })}
        word={(run) => ({color: run.accent ? c.caption_ink : 'inherit'})}
        under={(line) => <div style={{...fill, backgroundColor: line % 2 === 0 ? c.caption_plate : c.accent}} />}
      />
    );
  },
  Caption: (props) => {
    const {theme, layout} = props;
    const {c} = useLook(theme);
    return (
      <Band
        {...props}
        enter={(frame) => ({scale: String([1.14, 0.97][frame] ?? 1)})}
        plate={() => <Bubble theme={theme} h={layout.lineHeight} />}
        word={(word, {active, since}) => (
          <span style={{display: 'inline-block', position: 'relative', color: active ? c.caption_active_ink : c.caption_ink}}>
            {active ? (
              <span style={{...fill, inset: `${layout.lineHeight * 0.13}px -10px ${layout.lineHeight * 0.09}px`, transform: `skewX(-10deg) scale(${[1.2, 1.08][Math.floor(since)] ?? 1})`, backgroundColor: c.caption_active_bg}} />
            ) : null}
            <span style={{position: 'relative'}}>{word.text}</span>
          </span>
        )}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    const label = <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: c.on_accent}} />;
    return sticker.shape === 'burst' ? (
      <>
        <div style={{...fill, inset: '-13%', clipPath: BURST(17, 0.78), backgroundColor: c.on_accent}} />
        <div style={{...fill, inset: '-8%', clipPath: BURST(17, 0.78), backgroundColor: c.accent}} />
        <div style={centred}>{label}</div>
      </>
    ) : (
      <>
        <div style={{...fill, transform: 'skewX(-10deg)', backgroundColor: c.accent, boxShadow: `0 0 0 10px ${c.on_accent}, 0 0 0 20px ${c.paper}`}} />
        <div style={centred}>{label}</div>
      </>
    );
  },
  stick: (since, left, overlay) => ({
    rotate: `${overlay.rotate}deg`,
    scale: String(slam(since) * (left < 3 ? Math.max(0, left / 3) : 1)),
  }),
  card: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.accent, color: c.on_accent, borderRadius: 0, boxShadow: `0 0 0 14px ${c.on_accent}, 22px 22px 0 14px ${c.on_accent}`};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.ink};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    return frame < pill.at ? null : (
      <div style={{...at(pill.rect), scale: String(slam(frame - pill.at))}}>
        <div style={{...fill, backgroundColor: c.bg, boxShadow: `0 0 0 12px ${c.ink}`, borderRadius: 0}} />
        <Typed pill={pill} theme={theme} colour={c.ink} caret={c.ink} />
      </div>
    );
  },
  Outro: ({outro, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    const {link} = outro;
    const held = stepped(frame, 3);
    return (
      <>
        <div style={{...at(outro.rect), rotate: '-6deg', transform: 'skewX(-8deg)'}}>
          <Words lines={outro.lines} size={outro.size} lineHeight={outro.lineHeight} theme={theme} line={(line) => (line === 0 ? {} : {marginLeft: outro.size * 0.3})}>
            {(run, {index}) => (
              <span style={{display: 'inline-block', scale: String(slam(frame - outro.at - index * 5)), translate: `${noise(held + index) * 4}px 0px`}}>
                <Inked text={run.text} size={outro.size} colour={c.paper} ink={c.on_accent} halo={c.paper} />
              </span>
            )}
          </Words>
        </div>
        {link && frame >= link.at ? (
          <div style={{...at(link.rect), rotate: '-3deg', scale: String(slam(frame - link.at))}}>
            <div style={{...fill, inset: '-8px -30px', backgroundColor: c.on_accent}} />
            <div style={centred}>
              <Label lines={[link.text]} size={link.size * 1.3} theme={theme} style={{color: c.accent}} />
            </div>
          </div>
        ) : null}
      </>
    );
  },
};


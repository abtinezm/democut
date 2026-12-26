import React from 'react';
import {useCurrentFrame} from 'remotion';
import {face} from '../fonts';
import type {Rect, Theme} from '../props';
import {
  Art,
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
  easeInOut,
  easeOut,
  fill,
  mix,
  useLook,
  useTold,
} from './kit';
import type {BackdropProps, LookKit, TitleProps} from './kit';

/**
 * A drawing office: one line weight, one signal colour, and dimensions that are
 * true. Every figure along an arrow is the size in pixels of what it measures.
 */
const THIN = 3;
const SHEET = {x: 60, y: 1722, w: 1030, h: 146};
/** What the first cell of the title block leaves for the name of the project. */
const NAME_ROOM = SHEET.w - 2 * 270 - 2 * 26 - 16;
/** How wide a letter of B612 Mono is, for a size of 1. */
const LETTER = 0.65;

const Grid: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c, k} = useLook(theme);
  const fine = mix(c.grid, 'transparent', 45);
  return (
    <div
      style={{
        ...fill,
        opacity: k('grid_strength'),
        background: [
          `linear-gradient(${c.grid} 0 4px, transparent 4px) 0 40px / 100% 180px`,
          `linear-gradient(90deg, ${c.grid} 0 4px, transparent 4px) 60px 0 / 180px 100%`,
          `linear-gradient(${fine} 0 2px, transparent 2px) 0 40px / 100% 36px`,
          `linear-gradient(90deg, ${fine} 0 2px, transparent 2px) 60px 0 / 36px 100%`,
        ].join(','),
      }}
    />
  );
};

/** A dimension: two arrows, two ticks, and the length they really are apart. */
const Dimension: React.FC<{
  readonly theme: Theme;
  readonly x: number;
  readonly y: number;
  readonly length: number;
  readonly upright?: boolean;
  readonly drawn: number;
}> = ({theme, x, y, length, upright = false, drawn}) => {
  const {c} = useLook(theme);
  const half = (length / 2) * drawn;
  return (
    <g transform={`translate(${x} ${y}) ${upright ? 'rotate(90)' : ''} translate(${length / 2} 0)`} stroke={c.line} strokeWidth={THIN} fill={c.line}>
      <path d={`M${-half} 0H${half}M${-half} -20V20M${half} -20V20`} fill="none" />
      <path d={`M${-half} 0l26-9v18zM${half} 0l-26-9v18z`} stroke="none" />
      <text
        textAnchor="middle"
        y={12}
        stroke={c.bg}
        strokeWidth={18}
        style={{...face(theme, 'mono_bold'), fontSize: 34, paintOrder: 'stroke', opacity: drawn >= 1 ? 1 : 0}}
      >
        {Math.round(length)}
      </text>
    </g>
  );
};

/** The part under study: a prompt and its cursor, exploded and hatched. */
const Part: React.FC<{readonly theme: Theme; readonly x: number; readonly y: number; readonly scale: number; readonly drawn: number}> = ({theme, x, y, scale, drawn}) => {
  const {c, k} = useLook(theme);
  const line = {
    fill: c.bg,
    stroke: c.line,
    strokeWidth: k('stroke') / scale,
    strokeLinejoin: 'round',
    pathLength: 1,
    strokeDasharray: '1 1',
    strokeDashoffset: 1 - drawn,
  } as const;
  const hatched = drawn >= 1 ? 'url(#hatch)' : c.bg;
  return (
    <g transform={`translate(${x} ${y}) scale(${scale})`}>
      <path d="M-120 240H1500M275-90V560" fill="none" stroke={c.line} strokeWidth={THIN / scale} strokeDasharray={`${44 / scale} ${12 / scale} ${8 / scale} ${12 / scale}`} opacity={0.7} />
      <circle cx={330} cy={240} r={110} fill="none" stroke={c.line} strokeWidth={THIN / scale} opacity={0.7} />
      <path d="M0 0L64-64H174L110 0Z" {...line} />
      <path d="M110 0L174-64 394 176 330 240Z" {...line} fill={hatched} />
      <path d="M330 240L394 176 174 416 110 480Z" {...line} />
      <path d="M0 0H110L330 240 110 480H0L220 240Z" {...line} />
      <path d="M560 390L624 326H954L890 390Z" {...line} />
      <path d="M890 390L954 326V416L890 480Z" {...line} fill={hatched} />
      <path d="M560 390H890V480H560Z" {...line} />
      <path d="M725 366V196H880" fill="none" stroke={c.accent} strokeWidth={k('stroke') / scale} opacity={drawn} />
    </g>
  );
};

const Hatch: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c} = useLook(theme);
  return (
    <defs>
      <pattern id="hatch" width={24} height={24} patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
        <path d="M0 0V24" stroke={c.line} strokeWidth={9} />
      </pattern>
    </defs>
  );
};

/** The title block, bottom right like on any sheet, filled in with the truth. */
const Cartouche: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const {c, k} = useLook(theme);
  const {turn, turns, project, french} = useTold();
  const cells = [
    [french ? 'Pièce' : 'Part', project],
    [french ? 'Échelle' : 'Scale', '1:1'],
    [french ? 'Feuille' : 'Sheet', `${turn + 1}/${turns}`],
  ];
  return (
    <div style={{...at(SHEET), display: 'flex', backgroundColor: c.bg, border: `${k('stroke')}px solid ${c.line}`, boxSizing: 'border-box'}}>
      {cells.map(([name, value], index) => (
        <div
          key={name}
          style={{
            flex: index === 0 ? '1 1 auto' : '0 0 270px',
            overflow: 'hidden',
            padding: '20px 26px',
            borderLeft: index === 0 ? undefined : `${THIN}px solid ${c.line}`,
            whiteSpace: 'nowrap',
            color: c.line,
          }}
        >
          <div style={{...face(theme, 'mono'), fontSize: 30, lineHeight: '42px'}}>{name}</div>
          <div style={{...face(theme, 'mono_bold'), fontSize: Math.max(26, Math.min(40, NAME_ROOM / (LETTER * value.length))), lineHeight: '50px', overflow: 'hidden', textOverflow: 'ellipsis'}}>{value}</div>
        </div>
      ))}
    </div>
  );
};

const Backdrop: React.FC<BackdropProps> = ({theme, role, box, title, steady}) => {
  const frame = useCurrentFrame();
  const {c} = useLook(theme);
  const drawn = steady ? 1 : easeInOut((frame + 4) / 22);
  // Under a short title there is a whole sheet left: draw the part at size.
  const below = title ? title.y + title.h + 70 : 1400;
  const room = role === 'title' ? Math.min(0.66, (1380 - below) / 480) : 0;

  if (role === 'cover') {
    return (
      <Ground colour={c.bg}>
        <div style={{...at(COVER), overflow: 'hidden'}}>
          <div style={{position: 'absolute', left: -92, top: -92, width: 1080, height: 1920}}>
            <Grid theme={theme} />
            <Art>
              <Hatch theme={theme} />
              <Part theme={theme} x={180} y={1490} scale={0.55} drawn={1} />
            </Art>
          </div>
        </div>
      </Ground>
    );
  }
  return (
    <Ground colour={c.bg}>
      <Grid theme={theme} />
      <Art>
        <Hatch theme={theme} />
        {role === 'end' ? null : <Part theme={theme} x={96} y={room > 0.4 ? below : 1572} scale={room > 0.4 ? room : 0.27} drawn={drawn} />}
        {box ? (
          <>
            <Dimension theme={theme} x={box.x} y={box.y - 34} length={box.w} drawn={drawn} />
            <Dimension theme={theme} x={1012} y={box.y} length={box.h} upright drawn={drawn} />
          </>
        ) : null}
        {role === 'title' && title ? <Dimension theme={theme} x={1012} y={title.y} length={title.h} upright drawn={drawn} /> : null}
      </Art>
      <Cartouche theme={theme} />
    </Ground>
  );
};

/** Letters before they are cast: their outline only, on the paper. */
const outline = (paper: string, line: string, width: number): React.CSSProperties => ({
  color: paper,
  WebkitTextStroke: `${width}px ${line}`,
  paintOrder: 'stroke fill',
});

const Title: React.FC<TitleProps> = ({lines, size, lineHeight, theme, delay, photo}) => {
  const frame = useCurrentFrame();
  const {c, k} = useLook(theme);
  const plotted = (line: number) => (delay < 0 ? 1 : easeOut((frame - delay - line * 4 + 1) / 9));

  return (
    <Words
      lines={lines}
      size={size}
      lineHeight={lineHeight}
      theme={theme}
      line={(line) => ({
        clipPath: plotted(line) < 1 ? `inset(-20% ${104 * (1 - plotted(line))}% -20% -4%)` : undefined,
        ...(photo ? {backgroundColor: c.bg, padding: `0 ${size * 0.1}px`} : {}),
      })}
    >
      {(run) => <span style={run.accent ? outline(c.bg, c.line, Math.max(8, k('stroke') * 2)) : {color: c.ink}}>{run.text}</span>}
    </Words>
  );
};

const Boxed: React.FC<{readonly rect: Rect; readonly theme: Theme; readonly ground: string; readonly drawn: number; readonly children: React.ReactNode}> = ({
  rect,
  theme,
  ground,
  drawn,
  children,
}) => {
  const {c, k} = useLook(theme);
  return (
    <div style={{...at(rect), clipPath: `inset(-8px ${103 * (1 - drawn)}% -8px -8px)`}}>
      <div style={{...fill, backgroundColor: ground, boxShadow: `inset 0 0 0 ${k('stroke')}px ${c.line}`}} />
      {children}
    </div>
  );
};

export const blueprint: LookKit = {
  Backdrop,
  Title,
  Frame: (props) => {
    const {theme} = props;
    const {c, k} = useLook(theme);
    return (
      <Surface
        {...props}
        enter={(frame) => ({clipPath: `inset(0 ${100 * (1 - easeInOut((frame + 2) / 12))}% 0 0)`})}
        over={<div style={{...fill, boxShadow: `inset 0 0 0 ${k('stroke')}px ${c.line}`}} />}
      />
    );
  },
  Focus: ({rect, theme}) => {
    const frame = useCurrentFrame();
    const {c, k} = useLook(theme);
    const drawn = easeInOut((frame - 4) / 14);
    const [w, h] = [rect.w + 40, rect.h + 40];
    return frame < 4 || frame > 58 ? null : (
      <svg width={w} height={h} style={{position: 'absolute', left: rect.x - 20, top: rect.y - 20, overflow: 'visible'}}>
        <rect width={w} height={h} fill="none" stroke={c.accent} strokeWidth={k('stroke') + 2} pathLength={1} strokeDasharray="1 1" strokeDashoffset={1 - drawn} />
      </svg>
    );
  },
  Plate: ({block, theme}) => {
    const {c, k} = useLook(theme);
    return (
      <Plates
        block={block}
        theme={theme}
        plate={(_, since, gone) => ({
          backgroundColor: c.bg,
          boxShadow: `inset 0 0 0 ${k('stroke')}px ${c.line}`,
          clipPath: `inset(0 ${100 * Math.max(gone, 1 - easeOut((since + 1) / 8))}% 0 0)`,
        })}
        word={(run) => ({color: run.accent ? c.accent : c.ink})}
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
        enter={(frame) => ({clipPath: frame < 4 ? `inset(0 ${100 - 25 * (frame + 1)}% 0 -20px)` : undefined})}
        plate={() => <div style={{...fill, inset: '4px -16px 0', backgroundColor: c.caption_plate}} />}
        word={(word, {active}) => (
          <>
            {active ? <span style={{...fill, inset: '4px 0 0', backgroundColor: c.caption_active_bg, boxShadow: `inset 0 0 0 4px ${c.caption_active_ink}`}} /> : null}
            <span style={{position: 'relative', color: active ? c.caption_active_ink : c.caption_ink}}>{word.text}</span>
          </>
        )}
      />
    );
  },
  Sticker: ({sticker, theme}) => {
    const {c} = useLook(theme);
    const plain = sticker.shape === 'tape';
    const colour = plain ? c.line : c.accent;
    return (
      <div style={{...centred, backgroundColor: c.bg, border: `10px solid ${colour}`, borderRadius: sticker.shape === 'burst' ? '50%' : 0}}>
        <Label lines={sticker.lines} size={sticker.size} theme={theme} style={{color: colour}} />
      </div>
    );
  },
  stick: (since, left, overlay) => ({
    // The office stamp: it falls on the sheet and does not move again.
    scale: String((1 + 0.5 * (1 - clamp((since + 1) / 4))) * clamp((left + 5) / 5)),
    rotate: `${overlay.rotate}deg`,
  }),
  card: (theme) => {
    const {c, k} = useLook(theme);
    return {backgroundColor: c.bg, color: c.accent, borderRadius: 0, boxShadow: `inset 0 0 0 ${k('stroke')}px ${c.line}`};
  },
  chip: (theme) => {
    const {c} = useLook(theme);
    return {backgroundColor: c.bg, color: c.ink, borderRadius: 0};
  },
  Pill: ({pill, theme}) => {
    const frame = useCurrentFrame();
    const {c} = useLook(theme);
    return frame < pill.at ? null : (
      <Boxed rect={pill.rect} theme={theme} ground={c.bg} drawn={easeInOut((frame - pill.at + 2) / 10)}>
        <Typed pill={pill} theme={theme} colour={c.ink} caret={c.accent} />
      </Boxed>
    );
  },
  Outro: ({outro, theme}) => {
    const frame = useCurrentFrame();
    const {c, k} = useLook(theme);
    const {link, rect} = outro;
    const drawn = (delay: number) => easeInOut((frame - outro.at - delay + 2) / 14);
    const guides = outro.lines.flatMap((_, line) => [0.14, 0.86].map((part) => rect.y + (line + part) * outro.lineHeight));
    return (
      <>
        <Art>
          {guides.map((y) => (
            <path key={y} d={`M0 ${y}H${1080 * drawn(0)}`} stroke={c.line} strokeWidth={THIN} opacity={0.8} />
          ))}
          <Dimension theme={theme} x={1012} y={rect.y} length={rect.h} upright drawn={drawn(6)} />
        </Art>
        <div style={at(rect)}>
          <Words
            lines={outro.lines}
            size={outro.size}
            lineHeight={outro.lineHeight}
            theme={theme}
            line={(line) => ({clipPath: drawn(line * 5) < 1 ? `inset(-20% ${104 * (1 - drawn(line * 5))}% -20% -4%)` : undefined})}
          >
            {(run, {last}) => <span style={last ? {color: c.ink} : outline(c.bg, c.line, k('stroke') * 2)}>{run.text}</span>}
          </Words>
        </div>
        {link && frame >= link.at ? (
          <Boxed rect={link.rect} theme={theme} ground={c.caption_active_bg} drawn={easeInOut((frame - link.at + 2) / 10)}>
            <div style={centred}>
              <Label lines={[link.text]} size={link.size} theme={theme} style={{color: c.caption_active_ink}} />
            </div>
          </Boxed>
        ) : null}
      </>
    );
  },
};

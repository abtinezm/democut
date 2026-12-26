import React from 'react';
import {AbsoluteFill} from 'remotion';
import {Captions} from './components/Captions';
import {CropMarks} from './components/CropMarks';
import {Line} from './components/Display';
import {Hud} from './components/Hud';
import {Halftone, Overlays} from './components/Stickers';
import {Timeline} from './components/Timeline';
import {Wordmark} from './components/Wordmark';
import {face} from './fonts';
import {cutAt} from './lib/cut';
import type {Overlay, Rect, Scene, StickerOverlay, Theme, TitleScene} from './props';
import {Pill} from './scenes/TitleScene';

/**
 * The identity on one sheet, drawn by the components the videos are drawn
 * with: if one of them changes, so does the board. `tools/make_review_sheets.py`
 * renders frame BOARD_FRAME of it.
 */
export type BoardProps = {
  readonly theme: Theme;
  readonly emoji: readonly string[];
  readonly photo: {readonly src: string; readonly credit: string} | null;
  /** The narration envelope the timeline strip shows. */
  readonly wave: readonly number[];
};

export const BOARD = {width: 2400, height: 1800, fps: 30, durationInFrames: 120} as const;

const panel = (x: number, y: number, w: number, h: number, colour: string): React.CSSProperties => ({
  position: 'absolute',
  left: x,
  top: y,
  width: w,
  height: h,
  backgroundColor: colour,
  overflow: 'hidden',
});

const Note: React.FC<{readonly theme: Theme; readonly x: number; readonly y: number; readonly colour: string; readonly children: React.ReactNode}> = ({
  theme,
  x,
  y,
  colour,
  children,
}) => (
  <div style={{...face(theme, 'mono_bold'), position: 'absolute', left: x, top: y, fontSize: 24, color: colour, whiteSpace: 'pre'}}>
    {children}
  </div>
);

const sticker = (
  text: string,
  box: Rect,
  size: number,
  tone: StickerOverlay['tone'],
  shape: StickerOverlay['shape'],
  rotate: number,
): StickerOverlay => ({kind: 'sticker', at: 0, until: 999, box, rotate, lines: text.split('\n'), size, tone, shape});

const clip = (id: string, from: number, rec: boolean): Scene => {
  const scene: TitleScene = {
    id,
    type: 'title',
    from,
    durationInFrames: 30,
    opening: from === 0,
    steady: false,
    tone: 'ink',
    headline: null,
    overlays: [],
    pulses: [],
    shakes: [],
    timecode: from + 97,
    rec,
    title: {lines: [], size: 1, lineHeight: 1, rect: {x: 0, y: 0, w: 1, h: 1}},
    pill: null,
    wordmark: null,
    repo: '',
    background: null,
  };
  return scene;
};

export const BrandBoard: React.FC<BoardProps> = ({theme, emoji, photo, wave}) => {
  const {ink, paper, volt, tomato} = theme.tones;
  const swatches = [
    {name: 'Ink', use: 'le fond', w: 640, tone: ink},
    {name: 'Paper', use: 'le papier', w: 560, tone: paper},
    {name: 'Volt', use: 'LA couleur', w: 760, tone: volt},
    {name: 'Tomato', use: 'avant', w: 200, tone: tomato},
  ];
  const greys = [theme.surface, theme.border, theme.muted];
  const cut = cutAt(0.62, 860, 640);
  const word = (
    <div style={{...face(theme, 'display'), position: 'absolute', inset: 0, backgroundColor: tomato.ground, color: tomato.ink, fontSize: 268, letterSpacing: '-0.02em', display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
      COUPE
    </div>
  );
  const stuck: Overlay[] = [
    sticker('AVANT', {x: 60, y: 96, w: 400, h: 150}, 104, 'tomato', 'stamp', 5),
    sticker('APRÈS', {x: 520, y: 80, w: 390, h: 150}, 104, 'volt', 'stamp', -4),
    sticker('LIEN\nEN BIO', {x: 985, y: 60, w: 330, h: 330}, 72, 'tomato', 'burst', 8),
    sticker('LE PROMPT', {x: 90, y: 316, w: 400, h: 96}, 62, 'paper', 'tape', -3),
    {kind: 'counter', at: 0, until: 999, box: {x: 632, y: 290, w: 250, h: 250}, rotate: 5, value: 7, from: 0, decimals: 0, prefix: '', suffix: '', label: 'fichiers', size: 170, labelSize: 48},
    ...emoji.map((src, index): Overlay => ({
      kind: 'emoji', at: 0, until: 999, src, rotate: index % 2 === 0 ? -6 : 7,
      box: {x: 56 + index * 106, y: 462, w: 102, h: 102},
    })),
  ];

  return (
    <AbsoluteFill style={{backgroundColor: ink.ground}}>
      <div style={panel(0, 0, 1540, 640, volt.ground)}>
        <CropMarks rect={{x: 70, y: 70, w: 1400, h: 500}} colour={volt.ink} pulses={[]} gap={0} />
        <div style={{position: 'absolute', left: 200, top: 150}}>
          <Wordmark width={1120} ink={volt.ink} cut={volt.cut} delay={0} />
        </div>
        <div style={{...face(theme, 'accent'), position: 'absolute', left: 208, top: 446, fontSize: 84, color: volt.ink}}>
          la salle de montage
        </div>
      </div>

      <div style={panel(1540, 0, 860, 640, ink.ground)}>
        <div style={{position: 'absolute', inset: 0, ...cut.half(-1)}}>{word}</div>
        <div style={{position: 'absolute', inset: 0, ...cut.half(1)}}>{word}</div>
        {cut.blades.map((blade) => (
          <div key={blade} style={{position: 'absolute', inset: 0, backgroundColor: volt.ground, clipPath: blade}} />
        ))}
      </div>

      {swatches.map(({name, use, w, tone}, index) => {
        const x = swatches.slice(0, index).reduce((sum, item) => sum + item.w, 0);
        return (
          <div key={name} style={{...panel(x, 640, w, 300, tone.ground), color: tone.ink}}>
            <div style={{...face(theme, 'display'), position: 'absolute', left: 34, bottom: 62, fontSize: w > 300 ? 92 : 48, letterSpacing: '-0.02em'}}>{name}</div>
            <Note theme={theme} x={36} y={30} colour={tone.ink}>{w > 300 ? `${tone.ground}   ${use}` : tone.ground}</Note>
          </div>
        );
      })}
      {greys.map((grey, index) => (
        <div key={grey} style={panel(2160, 640 + index * 100, 240, 100, grey)}>
          <Note theme={theme} x={24} y={34} colour={index === 2 ? ink.ground : ink.ink}>{grey}</Note>
        </div>
      ))}

      <div style={panel(0, 940, 1010, 860, paper.ground)}>
        <div style={{position: 'absolute', left: 60, top: 54}}>
          <Line runs={[{text: 'Personne ne', accent: false}]} size={148} lineHeight={146} colour={paper.ink} theme={theme} />
          <Line runs={[{text: 'lit ton', accent: false}, {text: 'écran', accent: true}]} size={148} lineHeight={156} colour={paper.ink} theme={theme} />
        </div>
        <Note theme={theme} x={64} y={374} colour={paper.ink}>{theme.fonts.display.family} / titres, sous-titres</Note>
        <div style={{...face(theme, 'accent'), position: 'absolute', left: 62, top: 420, fontSize: 112, color: paper.ink}}>un mot, un seul</div>
        <Note theme={theme} x={64} y={562} colour={paper.ink}>{theme.fonts.accent.family} / l’accent</Note>
        <Pill
          pill={{lines: ['democut render plan.json'], size: 48, lineHeight: 62, rect: {x: 62, y: 618, w: 880, h: 116}, at: 0}}
          theme={theme}
          pulses={[]}
          dark
        />
        <Note theme={theme} x={64} y={758} colour={paper.ink}>{theme.fonts.mono_bold.family} / commandes, timecodes</Note>
        <div style={{...face(theme, 'label'), position: 'absolute', left: 64, bottom: 28, fontSize: 24, color: theme.muted}}>Trois familles, licence OFL, fournies dans le dépôt.</div>
      </div>

      <div style={panel(1010, 940, 1390, 860, ink.ground)}>
        {photo ? (
          <div style={{position: 'absolute', left: 930, top: 420, width: 400, height: 380, overflow: 'hidden', rotate: '3deg', border: `12px solid ${paper.ground}`, boxSizing: 'border-box'}}>
            <Halftone src={photo.src} theme={theme} tone="volt" />
          </div>
        ) : null}
        <Overlays overlays={stuck} theme={theme} />
        <Hud
          scenes={[clip('rush', 0, true)]}
          theme={theme}
          hud={{y: 24, size: 28, height: 46, disclosure: '', disclosureSize: 26}}
          column={{x: 30, w: 900}}
        />
        <Captions
          pops={[{scene: 'a', from: 0, durationInFrames: 120, size: 88, tones: [{at: 0, tone: 'ink'}], words: [
            {text: 'Un', from: 0, to: 20},
            {text: 'clic,', from: 20, to: 40},
            {text: 'coupé.', from: 40, to: 120},
          ]}]}
          theme={theme}
          layout={{top: 618, lineHeight: 104, style: 'surligne'}}
          column={{x: 40, w: 850}}
        />
        <Timeline
          total={BOARD.durationInFrames}
          scenes={[clip('a', 0, true), clip('b', 26, false), clip('c', 62, false), clip('d', 94, false)]}
          theme={theme}
          strip={{y: 752, h: 56, wave}}
          column={{x: 40, w: 850}}
        />
        {photo ? <Note theme={theme} x={40} y={824} colour={theme.muted}>{photo.credit}</Note> : null}
      </div>
    </AbsoluteFill>
  );
};

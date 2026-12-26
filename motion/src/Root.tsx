import React from 'react';
import {Composition, type CalculateMetadataFunction} from 'remotion';
import {BOARD, BrandBoard, type BoardProps} from './BrandBoard';
import {Cover} from './Cover';
import {DemoCut} from './DemoCut';
import {ensureFonts, loadMotionFonts} from './fonts';
import house from './house.json';
import type {MotionProps, Theme} from './props';
import {boardWidth, STYLE_BOARD, StyleBoard, type StyleBoardProps} from './StyleBoard';

/** The house defaults, as `theme_of` writes them for the democut preset. */
const HOUSE = house as Theme;

/**
 * `democut render --engine motion` passes the real props with
 * `--props=props.json`; Remotion shallow-merges them over the defaults below,
 * and `calculateMetadata` takes the duration from them.
 *
 * The defaults are a small, media-free sample so `npx remotion studio` opens
 * on something. For a real plan, write its props and public directory first:
 *
 *   python -m democut motion-props examples/cli/edit-plan.json --out .motion-preview
 *   npx remotion studio --public-dir=../.motion-preview/public \
 *     --props=../.motion-preview/props.json
 */
const SAMPLE: MotionProps = {
  schema: 2,
  project: 'democut',
  language: 'en',
  theme: HOUSE,
  output: {width: 1080, height: 1920, fps: 30, durationInFrames: 90},
  hud: {y: 208, size: 28, height: 46, disclosure: '', disclosureSize: 26},
  timeline: {y: 1560, h: 56, wave: []},
  caption: {top: 1421, lineHeight: 115, style: 'surligne'},
  column: {x: 40, w: 910},
  audio: null,
  cover: null,
  captions: [],
  scenes: [
    {
      id: 'end',
      type: 'cta',
      from: 0,
      durationInFrames: 90,
      opening: true,
      steady: false,
      tone: 'paper',
      headline: null,
      overlays: [],
      pulses: [{at: 40, strength: 0.03}],
      shakes: [],
      timecode: 0,
      rec: false,
      title: {
        lines: [[{text: 'Salle de', accent: false}], [{text: 'montage.', accent: true}]],
        size: 190,
        lineHeight: 190,
        rect: {x: 76, y: 380, w: 840, h: 380},
      },
      pill: null,
      wordmark: {x: 76, y: 1240, w: 420, h: 98, at: 12},
      repo: '',
      background: null,
    },
  ],
  transitions: [],
};

const calculateMetadata: CalculateMetadataFunction<MotionProps> = async ({props}) => {
  await ensureFonts(props.theme);
  return {
    durationInFrames: props.output.durationInFrames,
    fps: props.output.fps,
    width: props.output.width,
    height: props.output.height,
  };
};

const coverMetadata: CalculateMetadataFunction<MotionProps> = async ({props}) => {
  await ensureFonts(props.theme);
  return {};
};

const BOARD_SAMPLE: BoardProps = {theme: SAMPLE.theme, emoji: [], photo: null, wave: []};

const loadBoardFonts: CalculateMetadataFunction<BoardProps> = async () => {
  await loadMotionFonts();
  return {};
};

const STYLE_SAMPLE: StyleBoardProps = {video: SAMPLE, panels: [{label: 'Fin', frame: 80}], caption: 'volt'};

const loadStyleFonts: CalculateMetadataFunction<StyleBoardProps> = async ({props}) => {
  await Promise.all([props.video, ...(props.others ?? [])].map(({theme}) => ensureFonts(theme)));
  // `Freeze` cannot go past the end of the composition it is in.
  const lengths = [props.video, ...(props.others ?? [])].map(({output}) => output.durationInFrames);
  return {durationInFrames: Math.max(...lengths), width: boardWidth(props.panels.length)};
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="DemoCut"
        component={DemoCut}
        durationInFrames={300}
        fps={30}
        width={1080}
        height={1920}
        calculateMetadata={calculateMetadata}
        defaultProps={SAMPLE}
      />
      <Composition
        id="Cover"
        component={Cover}
        durationInFrames={1}
        fps={30}
        width={1080}
        height={1920}
        calculateMetadata={coverMetadata}
        defaultProps={SAMPLE}
      />
      <Composition
        id="BrandBoard"
        component={BrandBoard}
        {...BOARD}
        calculateMetadata={loadBoardFonts}
        defaultProps={BOARD_SAMPLE}
      />
      <Composition
        id="StyleBoard"
        component={StyleBoard}
        {...STYLE_BOARD}
        calculateMetadata={loadStyleFonts}
        defaultProps={STYLE_SAMPLE}
      />
    </>
  );
};

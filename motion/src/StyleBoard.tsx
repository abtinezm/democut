import React from 'react';
import {AbsoluteFill, Freeze, Sequence} from 'remotion';
import {DemoCut} from './DemoCut';
import {face} from './fonts';
import type {MotionProps} from './props';

/**
 * Frames of a video side by side: what a style looks like before a full
 * render, on a sample (`democut/style_board.py`) or on the scenes of somebody's
 * plan (`democut/storyboard.py`). They write the props and pick the frames;
 * nothing here is drawn specially for the board.
 */
export type StyleBoardProps = {
  readonly video: MotionProps;
  /** The same video with another opening, for the panels that name one. */
  readonly others?: readonly MotionProps[];
  readonly panels: readonly {readonly label: string; readonly frame: number; readonly other?: number}[];
  /** The style in one line, under the panels. */
  readonly caption: string;
};

const PANEL = {w: 540, h: 960} as const;
const GAP = 24;
const LABEL = 56;
const FOOT = 80;

export const boardWidth = (panels: number) => panels * PANEL.w + (panels + 1) * GAP;

export const STYLE_BOARD = {
  width: boardWidth(4),
  height: GAP + LABEL + PANEL.h + FOOT,
  fps: 30,
  durationInFrames: 1,
} as const;

export const StyleBoard: React.FC<StyleBoardProps> = ({video, others = [], panels, caption}) => {
  const {theme, output} = video;
  const {ground, ink, mark} = theme.tones.ink;
  const text: React.CSSProperties = {...face(theme, 'mono_bold'), fontSize: 26, color: ink, whiteSpace: 'pre'};

  return (
    <AbsoluteFill style={{backgroundColor: ground}}>
      {panels.map(({label, frame, other}, index) => (
        <div key={label} style={{position: 'absolute', left: GAP + index * (PANEL.w + GAP), top: GAP, width: PANEL.w}}>
          <div style={{...text, height: LABEL, display: 'flex', alignItems: 'center', columnGap: 14}}>
            <div style={{width: 10, height: 30, backgroundColor: mark}} />
            {label}
          </div>
          <div
            style={{
              position: 'relative',
              width: PANEL.w,
              height: PANEL.h,
              overflow: 'hidden',
              outline: `2px solid ${theme.muted}`,
            }}
          >
            <div
              style={{
                position: 'absolute',
                width: output.width,
                height: output.height,
                scale: String(PANEL.w / output.width),
                transformOrigin: '0 0',
              }}
            >
              <Sequence
                layout="none"
                durationInFrames={output.durationInFrames}
                width={output.width}
                height={output.height}
              >
                <Freeze frame={frame}>
                  <DemoCut {...(other === undefined ? video : others[other])} />
                </Freeze>
              </Sequence>
            </div>
          </div>
        </div>
      ))}
      <div style={{...text, position: 'absolute', left: GAP, right: GAP, bottom: 0, height: FOOT, display: 'flex', alignItems: 'center'}}>
        {caption}
      </div>
    </AbsoluteFill>
  );
};

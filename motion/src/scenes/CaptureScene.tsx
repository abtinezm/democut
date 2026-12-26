import React from 'react';
import {ramp, slide} from '../lib/beat';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {PosedMedia} from '../components/PosedMedia';
import {Proof} from '../components/Proof';
import {face} from '../fonts';
import type {CaptionStrip, CaptureScene as CaptureSceneProps, Theme} from '../props';

/** A recording or a produced file, filling the window under a moving camera. */
export const CaptureScene: React.FC<{
  readonly scene: CaptureSceneProps;
  readonly theme: Theme;
  readonly edge: string;
}> = ({scene, theme, edge}) => (
  <Proof
    scene={scene}
    theme={theme}
    edge={edge}
    background={theme.surface}
    footer={scene.strip ? <Strip strip={scene.strip} scene={scene} theme={theme} /> : null}
  >
    <PosedMedia
      media={scene.media}
      poses={scene.poses}
      theme={theme}
      viewfinder
      sceneDurationInFrames={scene.durationInFrames}
    />
  </Proof>
);

/** The command that made the file, typed along the bottom of the window. */
const Strip: React.FC<{
  readonly strip: CaptionStrip;
  readonly scene: CaptureSceneProps;
  readonly theme: Theme;
}> = ({strip, scene, theme}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const landed = slide(frame, fps, 6);
  const total = strip.lines.reduce((sum, line) => sum + line.length, 0);
  let left = Math.round(ramp(frame, [9, 9 + total / 2.4], [0, total]));

  return (
    <div
      style={{
        position: 'absolute',
        left: scene.window.x,
        width: scene.window.w,
        top: scene.window.y + scene.window.h - strip.height,
        height: strip.height,
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'center',
        padding: '0 28px',
        boxSizing: 'border-box',
        backgroundColor: theme.tones.ink.ground,
        borderTop: `6px solid ${theme.tones.ink.mark}`,
        clipPath: `inset(${(1 - Math.min(1, landed)) * 100}% 0 0 0)`,
      }}
    >
      {strip.lines.map((line) => {
        const shown = line.slice(0, Math.max(0, left));
        left -= line.length;
        return (
          <div key={line} style={{...face(theme, 'mono_bold'), fontSize: strip.size, lineHeight: 1.3, color: theme.tones.ink.ink, whiteSpace: 'pre', minHeight: '1.3em'}}>
            {shown}
          </div>
        );
      })}
    </div>
  );
};

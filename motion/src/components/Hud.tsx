import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {face} from '../fonts';
import {kitOf} from '../looks';
import type {Column, MotionProps, Scene, Theme} from '../props';

const two = (value: number): string => String(value).padStart(2, '0');

/** `MM:SS:FF`, the way an edit bench counts. */
const timecode = (frames: number, fps: number): string => {
  const seconds = Math.floor(frames / fps);
  return `${two(Math.floor(seconds / 60))}:${two(seconds % 60)}:${two(frames % fps)}`;
};

/** The plate every small label sits on, dressed by the look. */
export const chipOf = (theme: Theme, height: number): React.CSSProperties => ({
  height,
  display: 'flex',
  alignItems: 'center',
  backgroundColor: theme.tones.ink.ground,
  color: theme.tones.ink.ink,
  borderRadius: 6,
  whiteSpace: 'pre',
  ...kitOf(theme)?.chip(theme),
});

/**
 * The strip along the top of the proof: the timecode on the left -- the one of
 * the source, when there is one -- and on the right the number of the episode,
 * then what kind of picture this is. The disclosure is never animated and never leaves.
 */
export const Hud: React.FC<{
  readonly scenes: readonly Scene[];
  readonly theme: Theme;
  readonly hud: MotionProps['hud'];
  readonly column: Column;
}> = ({scenes, theme, hud, column}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const scene = [...scenes].reverse().find((item) => frame >= item.from) ?? scenes[0];
  const chip = chipOf(theme, hud.height);

  return (
    <div
      style={{
        position: 'absolute',
        left: column.x + 16,
        width: column.w - 32,
        top: hud.y,
        height: hud.height,
        display: 'flex',
        justifyContent: 'space-between',
      }}
    >
      <div style={{...chip, ...face(theme, 'mono_bold'), fontSize: hud.size, padding: '0 14px', columnGap: 12}}>
        {scene.rec ? (
          <div
            style={{
              width: 18,
              height: 18,
              borderRadius: 9,
              backgroundColor: Math.floor(frame / 12) % 2 === 0 ? theme.alert : theme.border,
            }}
          />
        ) : (
          <div style={{width: 6, height: 24, backgroundColor: theme.tones.ink.mark}} />
        )}
        {timecode(scene.timecode + frame - scene.from, fps)}
      </div>
      <div style={{display: 'flex', columnGap: 14}}>
        {hud.episode ? (
          <div style={{...chip, ...face(theme, 'label'), fontSize: hud.size, padding: '0 14px'}}>{hud.episode}</div>
        ) : null}
        {hud.disclosure ? (
          <div style={{...chip, ...face(theme, 'label'), fontSize: hud.disclosureSize, padding: '0 14px'}}>
            {hud.disclosure}
          </div>
        ) : null}
      </div>
    </div>
  );
};

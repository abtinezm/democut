import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import type {Column, MotionProps, Scene, Theme} from '../props';

const PADDING = 8;

/**
 * The edit itself, as a strip: one clip per scene, the narration's waveform
 * inside, a tick per second, and the Volt playhead.
 */
export const Timeline: React.FC<{
  readonly scenes: readonly Scene[];
  readonly theme: Theme;
  readonly strip: MotionProps['timeline'];
  readonly column: Column;
  /** Frames in the film. */
  readonly total: number;
}> = ({scenes, theme, strip, column, total}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const inner = column.w - 2 * PADDING;
  const at = (value: number): number => (value / total) * inner;
  const played = at(frame + 1);
  const seconds = Math.floor(total / fps);
  const {ground, ink} = theme.tones.ink;
  const clipTop = 12;
  const clipHeight = strip.h - clipTop - PADDING;
  const bar = strip.wave.length > 0 ? inner / strip.wave.length : 0;

  return (
    <div
      style={{
        position: 'absolute',
        left: column.x,
        top: strip.y,
        width: column.w,
        height: strip.h,
        borderRadius: 8,
        backgroundColor: ground,
        boxShadow: `0 0 0 2px ${theme.border}`,
      }}
    >
      <svg
        width={inner}
        height={strip.h}
        style={{position: 'absolute', left: PADDING, top: 0, overflow: 'visible'}}
      >
        {Array.from({length: seconds + 1}, (_, second) => (
          <rect
            key={second}
            x={at(second * fps)}
            y={3}
            width={2}
            height={second % 5 === 0 ? 7 : 4}
            fill={ink}
            opacity={0.55}
          />
        ))}
        {scenes.map((scene, index) => {
          const start = at(scene.from);
          const end = at(scenes[index + 1]?.from ?? total);
          const live = frame >= scene.from && frame < (scenes[index + 1]?.from ?? total);
          return (
            <rect
              key={scene.id}
              x={start + 1.5}
              y={clipTop}
              width={Math.max(2, end - start - 3)}
              height={clipHeight}
              rx={4}
              fill={live ? theme.border : theme.surface}
            />
          );
        })}
        {strip.wave.map((level, index) => {
          const tall = Math.max(2, level * (clipHeight - 8));
          return (
            <rect
              // eslint-disable-next-line react/no-array-index-key
              key={index}
              x={index * bar + bar * 0.2}
              y={clipTop + (clipHeight - tall) / 2}
              width={bar * 0.6}
              height={tall}
              fill={index * bar < played ? theme.tones.ink.mark : theme.muted}
              opacity={index * bar < played ? 1 : 0.55}
            />
          );
        })}
        <path
          d={`M${played - 9} -6H${played + 9}V6L${played + 2.5} 13V${strip.h + 5}H${played - 2.5}V13L${played - 9} 6Z`}
          fill={theme.tones.ink.mark}
          stroke={ground}
          strokeWidth={2}
        />
      </svg>
    </div>
  );
};

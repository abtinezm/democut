import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {beatFlash, slide} from '../lib/beat';
import type {Pulse, Rect} from '../props';

const LENGTH = 62;
const STROKE = 9;

const CORNERS = [
  {x: 0, y: 0, sx: 1, sy: 1},
  {x: 1, y: 0, sx: -1, sy: 1},
  {x: 0, y: 1, sx: 1, sy: -1},
  {x: 1, y: 1, sx: -1, sy: -1},
] as const;

/**
 * The four brackets that frame the proof. They fly in from outside, snap onto
 * the corners, and jump off them again on every beat.
 */
export const CropMarks: React.FC<{
  readonly rect: Rect;
  readonly colour: string;
  readonly pulses: readonly Pulse[];
  readonly gap?: number;
  readonly delay?: number;
}> = ({rect, colour, pulses, gap = 14, delay = 3}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const flash = beatFlash(frame, pulses);

  return (
    <>
      {CORNERS.map((corner, index) => {
        const landed = slide(frame, fps, delay + index);
        const away = gap + 150 * (1 - landed) + 12 * flash;
        return (
          <svg
            key={`${corner.x}-${corner.y}`}
            width={LENGTH}
            height={LENGTH}
            viewBox={`0 0 ${LENGTH} ${LENGTH}`}
            style={{
              position: 'absolute',
              left: rect.x + corner.x * rect.w - (corner.x === 0 ? away : LENGTH - away),
              top: rect.y + corner.y * rect.h - (corner.y === 0 ? away : LENGTH - away),
              scale: `${corner.sx} ${corner.sy}`,
              rotate: `${(1 - landed) * 40 * corner.sx * corner.sy}deg`,
            }}
          >
            <path
              d={`M${STROKE / 2} ${LENGTH}V${STROKE / 2}H${LENGTH}`}
              fill="none"
              stroke={colour}
              strokeWidth={STROKE + 3 * flash}
            />
          </svg>
        );
      })}
    </>
  );
};

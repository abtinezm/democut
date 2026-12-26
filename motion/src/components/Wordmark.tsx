import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {pop, ramp} from '../lib/beat';
import {MASK} from '../lib/mask';
import {WORDMARK} from '../wordmark';

const {cx, cy, dx, dy} = WORDMARK;
const [NX, NY] = [-dy, dx];
const REACH = 400;
const LINE = 96;
// Ground on both sides of the line: it never touches a letter of its own colour.
const KEYLINE = 29;

const half = (side: 1 | -1): string =>
  [
    [cx - REACH * dx, cy - REACH * dy],
    [cx + REACH * dx, cy + REACH * dy],
    [cx + REACH * (dx + side * NX), cy + REACH * (dy + side * NY)],
    [cx - REACH * (dx - side * NX), cy - REACH * (dy - side * NY)],
  ]
    .map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`)
    .join(' ');

/**
 * "DemoCut", its C sliced by the cut line. The slice is played, not just
 * drawn: the line shoots through and the two halves come apart.
 */
export const Wordmark: React.FC<{
  readonly width: number;
  readonly ink: string;
  readonly cut: string;
  readonly delay: number;
}> = ({width, ink, cut, delay}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const drawn = ramp(frame, [delay, delay + 5], [0, 1]);
  const apart = pop(frame, fps, delay + 4);
  const move = (side: 1 | -1): string =>
    `translate(${side * apart * (5 * NX + 7 * dx)} ${side * apart * (5 * NY + 7 * dy)})`;

  const slice = {
    x1: cx - LINE * dx,
    y1: cy - LINE * dy,
    x2: cx + LINE * dx * (2 * drawn - 1),
    y2: cy + LINE * dy * (2 * drawn - 1),
  };

  return (
    <svg width={width} viewBox={`0 0 ${WORDMARK.width} ${WORDMARK.height}`} style={{display: 'block'}}>
      <defs>
        <clipPath id="c-up">
          <polygon points={half(-1)} />
        </clipPath>
        <clipPath id="c-low">
          <polygon points={half(1)} />
        </clipPath>
        <mask id="c-key" maskUnits="userSpaceOnUse" x={0} y={0} width={WORDMARK.width} height={WORDMARK.height}>
          <rect width={WORDMARK.width} height={WORDMARK.height} fill={MASK.show} />
          <line {...slice} stroke={MASK.hide} strokeWidth={drawn ? KEYLINE : 0} />
        </mask>
      </defs>
      <path d="M4 40V4H40" fill="none" stroke={cut} strokeWidth={9} />
      <g mask="url(#c-key)">
        <path d={WORDMARK.rest} fill={ink} />
        <g transform={move(-1)}>
          <path d={WORDMARK.c} fill={ink} clipPath="url(#c-up)" />
        </g>
        <g transform={move(1)}>
          <path d={WORDMARK.c} fill={ink} clipPath="url(#c-low)" />
        </g>
      </g>
      <line {...slice} stroke={cut} strokeWidth={11} />
    </svg>
  );
};

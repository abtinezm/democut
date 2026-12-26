import React from 'react';
import {AbsoluteFill, useCurrentFrame, useVideoConfig} from 'remotion';
import {beatFlash} from '../lib/beat';
import type {Pulse, Theme, Tone} from '../props';
import {face} from '../fonts';

const PITCH = 74;
const HOLE = {w: 34, h: 44, radius: 9};
/** Right of the readable column, where TikTok draws its own buttons. */
const STRIP_RIGHT = 14;

/**
 * The ground a scene is printed on: one flat colour, a strip of film running
 * down the margin, and grain. Every scene paints its own, so a cut swaps the
 * whole picture rather than the content of a box.
 */
export const Stage: React.FC<{
  readonly theme: Theme;
  readonly tone: Tone;
  readonly pulses: readonly Pulse[];
  readonly edge: string;
  readonly film?: boolean;
}> = ({theme, tone, pulses, edge, film = true}) => {
  const frame = useCurrentFrame();
  const {height} = useVideoConfig();
  const {ground, ink} = theme.tones[tone];
  // The film runs at a steady speed and is yanked forward on every beat.
  const yanked = pulses.reduce(
    (sum, pulse) => sum + (frame > pulse.at ? 1 - Math.exp(-(frame - pulse.at) / 4) : 0),
    0,
  );
  const travel = (frame * 2.2 + yanked * PITCH * 1.5) % PITCH;
  const holes = Array.from({length: Math.ceil(height / PITCH) + 2}, (_, index) => index);
  const flash = beatFlash(frame, pulses);

  return (
    <AbsoluteFill style={{backgroundColor: ground}}>
      <div style={{position: 'absolute', right: STRIP_RIGHT, top: -travel, width: HOLE.w}}>
        {(film ? holes : []).map((hole) => (
          <div
            key={hole}
            style={{
              position: 'absolute',
              top: hole * PITCH,
              width: HOLE.w,
              height: HOLE.h,
              borderRadius: HOLE.radius,
              backgroundColor: ink,
              opacity: tone === 'ink' ? 0.13 + 0.2 * flash : 0.9,
            }}
          />
        ))}
      </div>
      <div
        style={{
          ...face(theme, 'mono_bold'),
          position: 'absolute',
          right: STRIP_RIGHT + HOLE.w + 10,
          top: 520,
          fontSize: 26,
          lineHeight: '30px',
          letterSpacing: 2,
          color: ink,
          opacity: tone === 'ink' ? 0.45 : 0.8,
          writingMode: 'vertical-rl',
          whiteSpace: 'pre',
        }}
      >
        {edge}
      </div>
      <Grain theme={theme} />
    </AbsoluteFill>
  );
};

const Grain: React.FC<{readonly theme: Theme}> = ({theme}) => {
  const frame = useCurrentFrame();
  const {width, height} = useVideoConfig();

  if (theme.grain <= 0) {
    return null;
  }
  // The plate is static and shifted every third frame: a moving seed would
  // recompute the turbulence on each one.
  const step = Math.floor(frame / 3);
  const shift = [(step * 37) % 80, (step * 53) % 80];

  return (
    <svg
      width={width + 80}
      height={height + 80}
      style={{position: 'absolute', left: -shift[0], top: -shift[1], opacity: theme.grain}}
    >
      <filter id="grain">
        <feTurbulence type="fractalNoise" baseFrequency="0.8" numOctaves={2} seed={7} />
        <feColorMatrix type="saturate" values="0" />
      </filter>
      <rect width="100%" height="100%" filter="url(#grain)" />
    </svg>
  );
};

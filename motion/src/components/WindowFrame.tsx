import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {pulseScale, shakeAt, slide} from '../lib/beat';
import type {Pulse, Theme, Tone, WindowBox} from '../props';

/** The hard offset shadow of a print laid on the table. No blur, no glow. */
const SHADOW = 12;

/**
 * The surface that carries the proof. It is solid from its first frame: it
 * arrives by moving, never by fading, so nothing behind shows through it.
 */
export const WindowFrame: React.FC<{
  readonly box: WindowBox;
  readonly theme: Theme;
  readonly tone: Tone;
  readonly background: string;
  readonly pulses: readonly Pulse[];
  readonly shakes: readonly number[];
  /** Lands dead still, for a scene whose pixels QA samples. */
  readonly steady: boolean;
  readonly opening: boolean;
  readonly children: React.ReactNode;
}> = ({box, theme, tone, background, pulses, shakes, steady, opening, children}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const landed = steady ? 1 : slide(frame + (opening ? 5 : 0), fps);
  const [shakeX, shakeY] = shakeAt(frame, shakes, theme.energy);
  const lift = (1 - landed) * theme.energy;

  return (
    <div
      style={{
        position: 'absolute',
        left: box.x,
        top: box.y,
        width: box.w,
        height: box.h,
        borderRadius: box.radius,
        overflow: 'hidden',
        backgroundColor: background,
        boxShadow: `${SHADOW}px ${SHADOW}px 0 0 ${tone === 'ink' ? theme.border : theme.tones.ink.ground}`,
        // Down from above and hinged on its bottom edge: the captions start
        // four pixels under it, and nothing here may ever cover them.
        translate: `${shakeX}px ${shakeY - 90 * lift}px`,
        transformOrigin: '50% 100%',
        rotate: `${-1.4 * lift}deg`,
        scale: String(pulseScale(frame, pulses, theme.energy) + 0.06 * lift),
      }}
    >
      {children}
    </div>
  );
};

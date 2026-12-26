import {interpolate, spring} from 'remotion';
import type {Pulse} from '../props';

/** Clamped linear interpolation, the one every component wants. */
export const ramp = (
  frame: number,
  input: readonly [number, number],
  output: readonly [number, number],
): number =>
  interpolate(frame, [...input], [...output], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

/** Things that pop: quick, underdamped, one clear overshoot. */
export const pop = (frame: number, fps: number, delay = 0): number =>
  spring({frame: frame - delay, fps, config: {damping: 11, mass: 0.55, stiffness: 190}});

/** Things that slide into place: stiff, a hint of weight at the end. */
export const slide = (frame: number, fps: number, delay = 0): number =>
  spring({frame: frame - delay, fps, config: {damping: 20, mass: 0.6, stiffness: 230}});

/** The card's scale: every beat hits at once and rings out over ten frames. */
export const pulseScale = (frame: number, pulses: readonly Pulse[], energy: number): number =>
  pulses.reduce((scale, pulse) => {
    const since = frame - pulse.at;
    if (since < 0 || since > 24) {
      return scale;
    }
    return scale + pulse.strength * energy * Math.exp(-since / 4.2) * Math.cos(since / 5);
  }, 1);

/** 1 on the beat, 0 ten frames later. Crop marks and highlights ride on it. */
export const beatFlash = (frame: number, pulses: readonly Pulse[]): number =>
  pulses.reduce((most, pulse) => {
    const since = frame - pulse.at;
    return since < 0 || since > 14 ? most : Math.max(most, Math.exp(-since / 3.4));
  }, 0);

const SHAKE_FRAMES = 6;

/** The impact shake: 4 px at most, dead after six frames. */
export const shakeAt = (
  frame: number,
  shakes: readonly number[],
  energy: number,
): readonly [number, number] => {
  for (const at of shakes) {
    const since = frame - at;
    if (since >= 0 && since < SHAKE_FRAMES) {
      const size = 4 * energy * (1 - since / SHAKE_FRAMES);
      return [size * (since % 2 === 0 ? 1 : -1), size * 0.7 * (since % 3 === 0 ? -1 : 1)];
    }
  }
  return [0, 0];
};

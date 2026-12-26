import {linearTiming} from '@remotion/transitions';
import type {
  TransitionPresentation,
  TransitionPresentationComponentProps,
  TransitionTiming,
} from '@remotion/transitions';
import React from 'react';
import {AbsoluteFill, useVideoConfig} from 'remotion';
import {cutAt} from './lib/cut';
import {MOVES} from './looks/transitions';
import type {HouseTransition, Theme, TransitionKind} from './props';

/**
 * The three ways a scene of the house look can end. No dissolve: nothing here
 * ever fades. The other looks bring their own (`looks/transitions.tsx`).
 *
 * Timing is linear with an exact frame count, because `democut/motion.py` lays
 * the narration on a timeline that accounts for the overlaps; each move then
 * shapes its own progress.
 */

type PropsWithColour = {readonly colour: string; readonly kind: TransitionKind; readonly theme: Theme};
type Presentation = React.FC<TransitionPresentationComponentProps<PropsWithColour>>;

/** The house cut: a Volt blade crosses the frame and the picture splits. */
const TheCut: Presentation = ({
  children,
  presentationDirection,
  presentationProgress,
  passedProps,
}) => {
  const {width, height} = useVideoConfig();
  const cut = cutAt(presentationProgress, width, height);

  if (presentationDirection === 'exiting') {
    if (cut.open <= 0) {
      return <AbsoluteFill>{children}</AbsoluteFill>;
    }
    return (
      <>
        <AbsoluteFill style={cut.half(-1)}>{children}</AbsoluteFill>
        <AbsoluteFill style={cut.half(1)}>{children}</AbsoluteFill>
      </>
    );
  }

  return (
    <>
      <AbsoluteFill style={{clipPath: cut.gap}}>
        <AbsoluteFill
          // Hinged on the window's bottom edge, so it never grows over the captions.
          style={{scale: String(1.16 - 0.16 * presentationProgress), transformOrigin: '50% 75%'}}
        >
          {children}
        </AbsoluteFill>
      </AbsoluteFill>
      {presentationProgress < 1
        ? cut.blades.map((blade) => (
            <AbsoluteFill key={blade} style={{backgroundColor: passedProps.colour, clipPath: blade}} />
          ))
        : null}
    </>
  );
};

/** Straight through the picture: in fast, and the next one lands from close up. */
const ZoomPunch: Presentation = ({children, presentationDirection, presentationProgress}) => {
  const exiting = presentationDirection === 'exiting';
  const p = presentationProgress;
  const switched = p >= 0.42;
  const landing = Math.min(1, Math.max(0, (p - 0.42) / 0.58));
  const settle = 1 - (1 - landing) ** 3;

  return (
    <AbsoluteFill
      style={{
        visibility: exiting === switched ? 'hidden' : 'visible',
        scale: String(exiting ? 1 + 3.2 * p ** 2 : 1.42 - 0.42 * settle),
        rotate: `${exiting ? -5 * p : 2.4 * (1 - settle)}deg`,
        filter: `blur(${(exiting ? 26 * p : 9 * (1 - settle)).toFixed(2)}px)`,
      }}
    >
      {children}
    </AbsoluteFill>
  );
};

/** The camera is thrown sideways and catches the next scene. */
const WhipPan: Presentation = ({children, presentationDirection, presentationProgress}) => {
  const {width} = useVideoConfig();
  const exiting = presentationDirection === 'exiting';
  const p = presentationProgress;
  const moved = p < 0.5 ? 16 * p ** 5 : 1 - (-2 * p + 2) ** 5 / 2;
  const speed = Math.sin(Math.PI * p) ** 2;
  const id = exiting ? 'whip-out' : 'whip-in';

  return (
    <AbsoluteFill
      style={{
        translate: `${(exiting ? -moved : 1 - moved) * width}px 0px`,
        filter: p > 0 && p < 1 ? `url(#${id})` : undefined,
      }}
    >
      <svg width={0} height={0} style={{position: 'absolute'}}>
        <filter id={id} x="-10%" width="120%">
          <feGaussianBlur stdDeviation={`${(speed * 48).toFixed(1)} 0`} />
        </filter>
      </svg>
      {children}
    </AbsoluteFill>
  );
};

const KINDS: Readonly<Record<HouseTransition, Presentation>> = {
  cut: TheCut,
  'zoom-punch': ZoomPunch,
  'whip-pan': WhipPan,
};

/** A look's own move, handed the same clock. */
const LookMove: Presentation = ({children, presentationDirection, presentationProgress, passedProps}) => {
  const Move = MOVES[passedProps.kind as keyof typeof MOVES];
  return (
    <Move entering={presentationDirection === 'entering'} p={presentationProgress} theme={passedProps.theme}>
      {children}
    </Move>
  );
};

export const presentationFor = (
  kind: TransitionKind,
  theme: Theme,
): TransitionPresentation<PropsWithColour> => ({
  component: kind in KINDS ? KINDS[kind as HouseTransition] : LookMove,
  props: {colour: theme.accentFill, kind, theme},
});

export const timingFor = (durationInFrames: number): TransitionTiming =>
  linearTiming({durationInFrames});

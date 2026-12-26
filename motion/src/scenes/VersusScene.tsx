import React from 'react';
import {AbsoluteFill, useCurrentFrame, useVideoConfig} from 'remotion';
import {CropMarks} from '../components/CropMarks';
import {Headline} from '../components/Display';
import {PosedMedia} from '../components/PosedMedia';
import {LookHeadline, NO_PULSES, markColour} from '../components/Proof';
import {Stage} from '../components/Stage';
import {Overlays} from '../components/Stickers';
import {WindowFrame} from '../components/WindowFrame';
import {pulseScale, shakeAt} from '../lib/beat';
import {cutAt} from '../lib/cut';
import {kitOf} from '../looks';
import type {LookKit} from '../looks/kit';
import {MOVES, REVEALS} from '../looks/transitions';
import type {Pose, Theme, VersusScene as VersusSceneProps} from '../props';

const STILL: readonly Pose[] = [
  {at: 0, scale: 1, x: 0, y: 0},
  {at: 1, scale: 1, x: 0, y: 0},
];

/**
 * The hook. Frame 0 is the raw recording, frozen and small in the middle of a
 * Tomato frame; the blade goes through the whole picture; the finished framing
 * fills the window behind it.
 */
export const VersusScene: React.FC<{
  readonly scene: VersusSceneProps;
  readonly theme: Theme;
  readonly edge: string;
}> = ({scene, theme, edge}) => {
  const frame = useCurrentFrame();
  const {width, height} = useVideoConfig();
  const progress = (frame - scene.cutAt) / scene.cutFrames;
  const kit = kitOf(theme);
  if (kit && theme.look) {
    return <LookVersus scene={scene} theme={theme} kit={kit} progress={progress} reveal={REVEALS[theme.look.slug]} />;
  }
  const cut = cutAt(progress, width, height);
  const before = <Before scene={scene} theme={theme} edge={edge} />;

  if (!cut.started) {
    return before;
  }
  const done = progress >= 1;

  return (
    <AbsoluteFill>
      {done ? null : cut.open <= 0 ? (
        before
      ) : (
        <>
          <AbsoluteFill style={cut.half(-1)}>{before}</AbsoluteFill>
          <AbsoluteFill style={cut.half(1)}>{before}</AbsoluteFill>
        </>
      )}
      <AbsoluteFill style={done ? undefined : {clipPath: cut.gap}}>
        <AbsoluteFill
          style={{
            scale: String(done ? 1 : 1.16 - 0.16 * progress),
            transformOrigin: `50% ${scene.window.y + scene.window.h}px`,
          }}
        >
          <After scene={scene} theme={theme} edge={edge} />
        </AbsoluteFill>
      </AbsoluteFill>
      {done
        ? null
        : cut.blades.map((blade) => (
            <AbsoluteFill key={blade} style={{backgroundColor: theme.accentFill, clipPath: blade}} />
          ))}
    </AbsoluteFill>
  );
};

/** The hook of a look: the raw frame on its poster, then the finished framing. */
const LookVersus: React.FC<{
  readonly scene: VersusSceneProps;
  readonly theme: Theme;
  readonly kit: LookKit;
  readonly progress: number;
  readonly reveal: keyof typeof MOVES;
}> = ({scene, theme, kit, progress, reveal}) => {
  const Move = MOVES[reveal];
  const {box, media} = scene.before;
  const before = (
    <AbsoluteFill>
      <kit.Backdrop theme={theme} role="hook" pulses={NO_PULSES} box={box} title={scene.headline ? {...scene.headline.rect, line: scene.headline.lineHeight} : null} steady={scene.steady} />
      <kit.Frame
        box={{...box, radius: scene.window.radius}}
        theme={theme}
        background={theme.surface}
        pulses={NO_PULSES}
        shakes={scene.shakes}
        steady={scene.steady}
        opening
      >
        <PosedMedia media={media} poses={STILL} theme={theme} viewfinder={false} sceneDurationInFrames={scene.durationInFrames} />
      </kit.Frame>
      {scene.headline ? <LookHeadline block={scene.headline} theme={theme} opening={scene.opening} /> : null}
      <Overlays overlays={scene.overlays.filter((item) => item.at < scene.cutAt)} theme={theme} />
    </AbsoluteFill>
  );
  if (progress <= 0) {
    return before;
  }
  const after = (
    <AbsoluteFill>
      <kit.Backdrop theme={theme} role="proof" pulses={scene.pulses} box={scene.window} title={null} steady={scene.steady} />
      <kit.Frame
        box={scene.window}
        theme={theme}
        background={theme.surface}
        pulses={NO_PULSES}
        shakes={scene.shakes}
        steady
        opening={false}
      >
        <PosedMedia media={scene.after} poses={scene.poses} theme={theme} viewfinder={false} sceneDurationInFrames={scene.durationInFrames} />
      </kit.Frame>
      <Overlays overlays={scene.overlays.filter((item) => item.at >= scene.cutAt)} theme={theme} />
    </AbsoluteFill>
  );
  if (progress >= 1) {
    return after;
  }
  return (
    <AbsoluteFill>
      <Move entering={false} p={progress} theme={theme}>
        {before}
      </Move>
      <Move entering p={progress} theme={theme}>
        {after}
      </Move>
    </AbsoluteFill>
  );
};

type Half = {
  readonly scene: VersusSceneProps;
  readonly theme: Theme;
  readonly edge: string;
};

const Before: React.FC<Half> = ({scene, theme, edge}) => {
  const frame = useCurrentFrame();
  const {box, media, rotate, tone} = scene.before;
  const [shakeX, shakeY] = shakeAt(frame, scene.shakes, theme.energy);

  return (
    <AbsoluteFill>
      <Stage theme={theme} tone={tone} pulses={NO_PULSES} edge={edge} />
      <div
        style={{
          position: 'absolute',
          left: box.x,
          top: box.y,
          width: box.w,
          height: box.h,
          overflow: 'hidden',
          rotate: `${rotate}deg`,
          translate: `${shakeX}px ${shakeY}px`,
          // A masked frame is sampled by QA: it does not breathe.
          scale: scene.steady ? undefined : String(pulseScale(frame, scene.pulses, theme.energy) + frame * 0.0016),
          boxShadow: `0 0 0 10px ${theme.tones.paper.ground}, 20px 24px 0 10px ${theme.tones.ink.ground}`,
        }}
      >
        <PosedMedia
          media={media}
          poses={STILL}
          theme={theme}
          viewfinder={false}
          sceneDurationInFrames={scene.durationInFrames}
        />
      </div>
      {scene.headline ? <Headline block={scene.headline} theme={theme} /> : null}
      <Overlays overlays={scene.overlays.filter((item) => item.at < scene.cutAt)} theme={theme} />
    </AbsoluteFill>
  );
};

const After: React.FC<Half> = ({scene, theme, edge}) => (
  <AbsoluteFill>
    <Stage theme={theme} tone={scene.tone} pulses={scene.pulses} edge={edge} />
    <WindowFrame
      box={scene.window}
      theme={theme}
      tone={scene.tone}
      background={theme.surface}
      pulses={scene.pulses}
      shakes={scene.shakes}
      steady
      opening={false}
    >
      <PosedMedia
        media={scene.after}
        poses={scene.poses}
        theme={theme}
        viewfinder={false}
        sceneDurationInFrames={scene.durationInFrames}
      />
    </WindowFrame>
    <CropMarks
      rect={scene.window}
      colour={markColour(scene, theme)}
      pulses={scene.pulses}
      delay={scene.cutAt + 3}
    />
    <Overlays overlays={scene.overlays.filter((item) => item.at >= scene.cutAt)} theme={theme} />
  </AbsoluteFill>
);

import React from 'react';
import {AbsoluteFill} from 'remotion';
import {CropMarks} from '../components/CropMarks';
import {Headline} from '../components/Display';
import {PosedMedia} from '../components/PosedMedia';
import {LookHeadline, NO_PULSES, markColour} from '../components/Proof';
import {Stage} from '../components/Stage';
import {Overlays} from '../components/Stickers';
import {WindowFrame} from '../components/WindowFrame';
import {kitOf} from '../looks';
import type {Pose, SplitScene as SplitSceneProps, Theme} from '../props';

const STILL: readonly Pose[] = [
  {at: 0, scale: 1, x: 0, y: 0},
  {at: 1, scale: 1, x: 0, y: 0},
];

/** Two pictures that only mean something together, one above the other. */
export const SplitScene: React.FC<{
  readonly scene: SplitSceneProps;
  readonly theme: Theme;
  readonly edge: string;
}> = ({scene, theme, edge}) => {
  const kit = kitOf(theme);
  if (kit) {
    const [first, last] = [scene.panels[0].window, scene.panels[scene.panels.length - 1].window];
    const box = {x: first.x, y: first.y, w: first.w, h: last.y + last.h - first.y};
    return (
      <AbsoluteFill>
        <kit.Backdrop theme={theme} role="proof" pulses={scene.pulses} box={box} title={null} steady={scene.steady} />
        {scene.panels.map((panel) => (
          <kit.Frame
            key={panel.window.y}
            box={panel.window}
            theme={theme}
            background={theme.surface}
            pulses={NO_PULSES}
            shakes={scene.shakes}
            steady={scene.steady}
            opening={scene.opening}
          >
            <PosedMedia
              media={panel.media}
              poses={STILL}
              theme={theme}
              viewfinder={false}
              sceneDurationInFrames={scene.durationInFrames}
            />
          </kit.Frame>
        ))}
        {scene.headline ? <LookHeadline block={scene.headline} theme={theme} opening={false} /> : null}
        <Overlays overlays={scene.overlays} theme={theme} />
        {kit.Front && !scene.steady ? <kit.Front theme={theme} role="proof" /> : null}
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill>
      <Stage theme={theme} tone={scene.tone} pulses={scene.pulses} edge={edge} />
      {scene.panels.map((panel, index) => (
        <React.Fragment key={panel.window.y}>
          <WindowFrame
            box={panel.window}
            theme={theme}
            tone={scene.tone}
            background={theme.surface}
            pulses={scene.pulses.filter((_, beat) => beat % 2 === index)}
            shakes={scene.shakes}
            steady={scene.steady}
            opening={scene.opening}
          >
            <PosedMedia
              media={panel.media}
              poses={STILL}
              theme={theme}
              viewfinder={false}
              sceneDurationInFrames={scene.durationInFrames}
            />
          </WindowFrame>
          <CropMarks
            rect={panel.window}
            colour={markColour(scene, theme)}
            pulses={scene.pulses.filter((_, beat) => beat % 2 === index)}
          />
        </React.Fragment>
      ))}
      {scene.headline ? <Headline block={scene.headline} theme={theme} /> : null}
      <Overlays overlays={scene.overlays} theme={theme} />
    </AbsoluteFill>
  );
};

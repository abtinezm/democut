import React from 'react';
import {AbsoluteFill} from 'remotion';
import type {HeadlineBlock, Pulse, Scene, Theme, WindowBox} from '../props';
import {kitOf} from '../looks';
import {CropMarks} from './CropMarks';
import {Headline} from './Display';
import {Stage} from './Stage';
import {Overlays} from './Stickers';
import {WindowFrame} from './WindowFrame';

/** What every scene with a window has in common: ground, window, marks, stickers. */
export const Proof: React.FC<{
  readonly scene: Scene & {readonly window: WindowBox};
  readonly theme: Theme;
  readonly edge: string;
  readonly background: string;
  readonly footer?: React.ReactNode;
  readonly children: React.ReactNode;
}> = ({scene, theme, edge, background, footer, children}) => {
  if (theme.look) {
    return (
      <LookProof scene={scene} theme={theme} background={background} footer={footer}>
        {children}
      </LookProof>
    );
  }
  return (
    <AbsoluteFill>
      <Stage theme={theme} tone={scene.tone} pulses={scene.pulses} edge={edge} />
      <WindowFrame
        box={scene.window}
        theme={theme}
        tone={scene.tone}
        background={background}
        pulses={scene.pulses}
        shakes={scene.shakes}
        steady={scene.steady}
        opening={scene.opening}
      >
        {children}
      </WindowFrame>
      {footer}
      <CropMarks rect={scene.window} colour={markColour(scene, theme)} pulses={scene.pulses} />
      {scene.headline ? <Headline block={scene.headline} theme={theme} /> : null}
      <Overlays overlays={scene.overlays} theme={theme} />
    </AbsoluteFill>
  );
};

/**
 * The same surfaces, drawn by a look. Under an opening headline the proof shows
 * through `scene.card`: what is in it stays where Python placed it for the
 * window, and only the frame around it is smaller.
 */
const LookProof: React.FC<{
  readonly scene: Scene & {readonly window: WindowBox};
  readonly theme: Theme;
  readonly background: string;
  readonly footer?: React.ReactNode;
  readonly children: React.ReactNode;
}> = ({scene, theme, background, footer, children}) => {
  const kit = kitOf(theme);
  if (!kit) {
    return null;
  }
  const {window, headline, opening} = scene;
  const card = scene.card ?? window;
  const role = scene.card ? 'hook' : 'proof';

  return (
    <AbsoluteFill>
      <kit.Backdrop theme={theme} role={role} pulses={scene.pulses} box={card} title={opening && headline ? {...headline.rect, line: headline.lineHeight} : null} steady={scene.steady} />
      <kit.Frame
        box={{...card, radius: window.radius}}
        theme={theme}
        background={background}
        pulses={scene.pulses}
        shakes={scene.shakes}
        steady={scene.steady}
        opening={opening}
        poster={scene.card !== undefined}
      >
        <div style={{position: 'absolute', left: window.x - card.x, top: window.y - card.y, width: window.w, height: window.h}}>
          {children}
        </div>
      </kit.Frame>
      {footer}
      {headline ? <LookHeadline block={headline} theme={theme} opening={opening} /> : null}
      <Overlays overlays={scene.overlays} theme={theme} />
      {kit.Front && !scene.steady ? <kit.Front theme={theme} role={role} /> : null}
    </AbsoluteFill>
  );
};

/** On the opening scene the headline is the poster; later it is a plate. */
export const LookHeadline: React.FC<{
  readonly block: HeadlineBlock;
  readonly theme: Theme;
  readonly opening: boolean;
}> = ({block, theme, opening}) => {
  const kit = kitOf(theme);
  if (!kit) {
    return null;
  }
  return opening && block.at === 0 ? (
    <div style={{position: 'absolute', left: block.rect.x, top: block.rect.y, width: block.rect.w, height: block.rect.h}}>
      <kit.Title lines={block.lines} size={block.size} lineHeight={block.lineHeight} theme={theme} delay={-60} role="hook" />
    </div>
  ) : (
    <kit.Plate block={block} theme={theme} />
  );
};

export const NO_PULSES: readonly Pulse[] = [];

/** The accent where it reads, the ground's own ink where it would not. */
export const markColour = (scene: {readonly tone: Scene['tone']}, theme: Theme): string =>
  theme.tones[scene.tone].mark;

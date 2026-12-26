import React from 'react';
import {AbsoluteFill, useCurrentFrame, useVideoConfig} from 'remotion';
import {CropMarks} from '../components/CropMarks';
import {Rising, markerFor} from '../components/Display';
import {markColour} from '../components/Proof';
import {Stage} from '../components/Stage';
import {Halftone, Overlays} from '../components/Stickers';
import {BrandMark} from '../components/BrandMark';
import {Wordmark} from '../components/Wordmark';
import {face} from '../fonts';
import {pop, pulseScale, ramp} from '../lib/beat';
import {kitOf} from '../looks';
import type {LookKit} from '../looks/kit';
import type {Column, CommandPill, Theme, TitleScene as TitleSceneProps} from '../props';

/** An opening title is on frame 0 whole: that frame is TikTok's preview. */
const SETTLED = -60;

/**
 * A full-frame statement, and the end card: a title as big as it goes, the one
 * command to remember, where to find it, and the name.
 */
export const TitleScene: React.FC<{
  readonly scene: TitleSceneProps;
  readonly theme: Theme;
  readonly column: Column;
  readonly edge: string;
}> = ({scene, theme, column, edge}) => {
  const kit = kitOf(theme);
  const frame = useCurrentFrame();
  if (kit) {
    return <LookTitleScene scene={scene} theme={theme} column={column} kit={kit} />;
  }
  const {ink} = theme.tones[scene.tone];
  const frameRect = {x: column.x, y: 192, w: column.w, h: 1350};

  return (
    <AbsoluteFill>
      <Stage theme={theme} tone={scene.tone} pulses={scene.pulses} edge={edge} />
      {scene.background ? (
        // A print the size of the frame marks: the captions keep a flat ground.
        <div style={{position: 'absolute', left: column.x, top: 192, width: column.w, height: 1212, overflow: 'hidden'}}>
          <AbsoluteFill
            style={{scale: String(1.04 + frame * 0.0012 + 0.8 * (pulseScale(frame, scene.pulses, theme.energy) - 1))}}
          >
            <Halftone
              src={scene.background.src}
              align={scene.background.align}
              theme={theme}
              tone={scene.tone === 'volt' ? 'tomato' : 'volt'}
            />
          </AbsoluteFill>
        </div>
      ) : null}
      <CropMarks rect={frameRect} colour={markColour(scene, theme)} pulses={scene.pulses} gap={0} />
      <div
        style={{
          position: 'absolute',
          left: scene.title.rect.x,
          top: scene.title.rect.y,
          width: scene.title.rect.w,
          scale: String(pulseScale(frame, scene.pulses, theme.energy)),
          transformOrigin: '0% 50%',
        }}
      >
        <Rising
          lines={scene.title.lines}
          size={scene.title.size}
          lineHeight={scene.title.lineHeight}
          colour={scene.background ? theme.tones.ink.ink : ink}
          strip={scene.background ? theme.tones.ink.ground : undefined}
          marker={scene.background ? theme.tones.tomato : markerFor(theme, scene.tone)}
          theme={theme}
          delay={scene.opening ? SETTLED : 3}
        />
      </div>
      {scene.pill ? <Pill pill={scene.pill} theme={theme} pulses={scene.pulses} dark={scene.tone !== 'ink'} /> : null}
      {scene.wordmark ? (
        <div style={{position: 'absolute', left: scene.wordmark.x, top: scene.wordmark.y}}>
          {frame >= scene.wordmark.at ? (
            <Wordmark width={scene.wordmark.w} ink={ink} cut={theme.tones[scene.tone].cut} delay={scene.wordmark.at} />
          ) : null}
        </div>
      ) : null}
      {scene.mark ? <BrandMark mark={scene.mark} theme={theme} ink={ink} /> : null}
      <Overlays overlays={scene.overlays} theme={theme} />
    </AbsoluteFill>
  );
};

/**
 * The same scene drawn by a look: the line, then -- on the end card -- the name
 * takes the frame at `outro.at` while the command stays where it was typed.
 */
const LookTitleScene: React.FC<{
  readonly scene: TitleSceneProps;
  readonly theme: Theme;
  readonly column: Column;
  readonly kit: LookKit;
}> = ({scene, theme, column, kit}) => {
  const frame = useCurrentFrame();
  const role = scene.type === 'cta' ? 'end' : 'title';
  const {title, outro} = scene;

  return (
    <AbsoluteFill>
      <kit.Backdrop theme={theme} role={role} pulses={scene.pulses} box={null} title={{...title.rect, line: title.lineHeight}} steady={scene.steady} />
      {scene.background ? (
        <div style={{position: 'absolute', left: column.x, top: 192, width: column.w, height: 1212, overflow: 'hidden', ...kit.photo?.(theme)}}>
          <AbsoluteFill style={{scale: String(1.04 + frame * 0.0012)}}>
            <Halftone src={scene.background.src} align={scene.background.align} theme={theme} tone="tomato" />
          </AbsoluteFill>
        </div>
      ) : null}
      {outro && frame >= outro.at ? (
        <kit.Outro outro={outro} theme={theme} />
      ) : (
        <div style={{position: 'absolute', left: title.rect.x, top: title.rect.y, width: title.rect.w, height: title.rect.h}}>
          <kit.Title
            lines={title.lines}
            size={title.size}
            lineHeight={title.lineHeight}
            theme={theme}
            delay={scene.opening ? SETTLED : 3}
            role={role}
            photo={scene.background !== null}
          />
        </div>
      )}
      {scene.mark ? <BrandMark mark={scene.mark} theme={theme} ink={theme.tones[scene.tone].ink} /> : null}
      {scene.pill ? <kit.Pill pill={scene.pill} theme={theme} /> : null}
      <Overlays overlays={scene.overlays} theme={theme} />
      {kit.Front && !scene.steady ? <kit.Front theme={theme} role={role} /> : null}
    </AbsoluteFill>
  );
};

/** The command, typed into a block that is ready for it. */
export const Pill: React.FC<{
  readonly pill: CommandPill;
  readonly theme: Theme;
  readonly pulses: TitleSceneProps['pulses'];
  readonly dark: boolean;
}> = ({pill, theme, pulses, dark}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const landed = pop(frame, fps, pill.at);
  const {ground, ink} = theme.tones[dark ? 'ink' : 'paper'];
  const total = pill.lines.reduce((sum, line) => sum + line.length, 0);
  let left = Math.round(ramp(frame, [pill.at + 4, pill.at + 4 + total / 2], [0, total]));

  if (frame < pill.at) {
    return null;
  }
  return (
    <div
      style={{
        position: 'absolute',
        left: pill.rect.x,
        top: pill.rect.y,
        width: pill.rect.w,
        height: pill.rect.h,
        boxSizing: 'border-box',
        padding: '0 44px',
        display: 'flex',
        flexDirection: 'column',
        justifyContent: 'center',
        borderRadius: Math.min(70, pill.rect.h / 2),
        backgroundColor: ground,
        boxShadow: `12px 14px 0 0 ${dark ? theme.accentFill : theme.border}`,
        scale: `${0.4 + 0.6 * landed} ${landed}`,
        rotate: `${(1 - landed) * 5 + (pulseScale(frame, pulses, theme.energy) - 1) * 30}deg`,
      }}
    >
      {pill.lines.map((line, index) => {
        const shown = Math.max(0, Math.min(line.length, left));
        const here = left >= 0 && (left < line.length || index === pill.lines.length - 1);
        left -= line.length;
        return (
          <div
            // eslint-disable-next-line react/no-array-index-key
            key={index}
            style={{...face(theme, 'mono_bold'), fontSize: pill.size, lineHeight: `${pill.lineHeight}px`, height: pill.lineHeight, display: 'flex', alignItems: 'center', color: ink, whiteSpace: 'pre'}}
          >
            {line.slice(0, shown)}
            {here ? (
              <span
                style={{
                  width: pill.size * 0.52,
                  height: pill.size,
                  marginLeft: 6,
                  backgroundColor: theme.tones[dark ? 'ink' : 'paper'].cut,
                  visibility: left < 0 || Math.floor(frame / 9) % 2 === 0 ? 'visible' : 'hidden',
                }}
              />
            ) : null}
          </div>
        );
      })}
    </div>
  );
};

import React from 'react';
import {AbsoluteFill, Img, staticFile} from 'remotion';
import {Rising, markerFor} from './components/Display';
import {chipOf} from './components/Hud';
import {NO_PULSES} from './components/Proof';
import {Stage} from './components/Stage';
import {ensureFonts, face} from './fonts';
import {kitOf} from './looks';
import {COVER} from './looks/kit';
import type {CoverProps, MotionProps, Theme} from './props';

/** Far enough before frame 0 for every spring to have settled. */
const LANDED = -120;

const Episode: React.FC<{readonly episode: CoverProps['episode']; readonly theme: Theme}> = ({episode, theme}) =>
  episode ? (
    <div
      style={{
        ...chipOf(theme, episode.rect.h),
        ...face(theme, 'label'),
        position: 'absolute',
        left: episode.rect.x,
        top: episode.rect.y,
        width: episode.rect.w,
        fontSize: episode.size,
        justifyContent: 'center',
      }}
    >
      {episode.text}
    </div>
  ) : null;

/**
 * The thumbnail: the hook as large as it goes, over the proof. Nothing comes
 * within the safe margin of an edge, film strip included: `cover_extent` in
 * `stage.py` accounts for the card's lean, ring and shadow, and QA reads the
 * margin back.
 */
export const Cover: React.FC<MotionProps> = ({cover, theme}) => {
  if (!cover) {
    return null;
  }
  const {title, card, tone} = cover;
  const kit = kitOf(theme);
  if (kit) {
    void ensureFonts(theme);
    return (
      <AbsoluteFill>
        <kit.Backdrop theme={theme} role="cover" pulses={NO_PULSES} box={card} title={{...title.rect, line: title.lineHeight}} steady />
        <AbsoluteFill style={{clipPath: `inset(${COVER.y}px ${COVER.x}px)`}}>
          {cover.src ? (
            <kit.Frame box={{...card, radius: 0}} theme={theme} background={theme.surface} pulses={NO_PULSES} shakes={[]} steady opening>
              <Img src={staticFile(cover.src)} style={{width: '100%', display: 'block'}} />
            </kit.Frame>
          ) : null}
          <div style={{position: 'absolute', left: title.rect.x, top: title.rect.y, width: title.rect.w}}>
            <kit.Title lines={title.lines} size={title.size} lineHeight={title.lineHeight} theme={theme} delay={LANDED} role="cover" />
          </div>
          <Episode episode={cover.episode} theme={theme} />
        </AbsoluteFill>
      </AbsoluteFill>
    );
  }

  return (
    <AbsoluteFill>
      <Stage theme={theme} tone={tone} pulses={NO_PULSES} edge="" film={false} />
      {cover.src ? (
        <div
          style={{
            position: 'absolute',
            left: card.x,
            top: card.y,
            width: card.w,
            height: card.h,
            overflow: 'hidden',
            rotate: '-2.5deg',
            boxShadow: `0 0 0 10px ${theme.tones.paper.ground}, 20px 24px 0 10px ${theme.tones.ink.ground}`,
          }}
        >
          <Img src={staticFile(cover.src)} style={{width: '100%', display: 'block'}} />
        </div>
      ) : null}
      <div style={{position: 'absolute', left: title.rect.x, top: title.rect.y, width: title.rect.w}}>
        <Rising
          lines={title.lines}
          size={title.size}
          lineHeight={title.lineHeight}
          colour={theme.tones[tone].ink}
          marker={markerFor(theme, tone)}
          theme={theme}
          delay={LANDED}
        />
      </div>
      <Episode episode={cover.episode} theme={theme} />
    </AbsoluteFill>
  );
};

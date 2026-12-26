import {Video} from '@remotion/media';
import React from 'react';
import {
  Freeze,
  Img,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {tag} from '../fonts';
import {pop, ramp} from '../lib/beat';
import {kitOf} from '../looks';
import type {Click, MaskChip, MediaLayer, Pose, Rect, Theme} from '../props';

/**
 * The capture itself, inside the window's content box, under a keyframed pose.
 *
 * The pose track is computed in Python (`democut/camera.py`) and interpolated
 * linearly here. That split is deliberate: the same arithmetic has to be
 * reproducible on the Python side, because it is what lets QA re-check a
 * privacy mask against the decoded pixels. Everything else in this project
 * eases in the browser; this one track does not.
 */
export const PosedMedia: React.FC<{
  readonly media: MediaLayer;
  readonly poses: readonly Pose[];
  readonly theme: Theme;
  readonly viewfinder: boolean;
  readonly sceneDurationInFrames: number;
}> = ({media, poses, theme, viewfinder, sceneDurationInFrames}) => {
  const frame = useCurrentFrame();
  const kit = kitOf(theme);
  const content = <MediaContent media={media} sceneDurationInFrames={sceneDurationInFrames} />;
  const ats = poses.map((pose) => pose.at);
  const scale = interpolate(frame, ats, poses.map((pose) => pose.scale), {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const x = interpolate(frame, ats, poses.map((pose) => pose.x), {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const y = interpolate(frame, ats, poses.map((pose) => pose.y), {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });

  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        scale: String(scale),
        translate: `${x}px ${y}px`,
      }}
    >
      <div
        style={{
          position: 'absolute',
          left: media.offsetX,
          top: media.offsetY,
          width: media.width,
          height: media.height,
        }}
      >
        {/* A look may treat the pixels; it never reaches the masks above them. */}
        {kit?.Media ? <kit.Media theme={theme}>{content}</kit.Media> : content}
        {viewfinder && media.highlight ? (
          kit?.Focus ? <kit.Focus rect={media.highlight} theme={theme} /> : <Viewfinder rect={media.highlight} theme={theme} />
        ) : null}
        {/* Over the brackets: nothing but the pointer is drawn on a private area. */}
        {media.masks.map((mask, index) => (
          // eslint-disable-next-line react/no-array-index-key
          <Mask key={`mask-${index}`} mask={mask} theme={theme} />
        ))}
        {media.clicks.length > 0 ? <Pointer clicks={media.clicks} theme={theme} /> : null}
      </div>
    </div>
  );
};

/**
 * A private area: an opaque chip, hatched so that it reads as a decision and
 * not as a hole. The stripes run at exactly 45 degrees, which is how QA tells
 * them from a source showing through (`hatch_stddev` in `ffmpeg.py`).
 */
const Mask: React.FC<{readonly mask: MaskChip; readonly theme: Theme}> = ({mask, theme}) => (
  <>
    <div
      style={{
        position: 'absolute',
        left: mask.x - mask.outset,
        top: mask.y - mask.outset,
        width: mask.w + 2 * mask.outset,
        height: mask.h + 2 * mask.outset,
        borderRadius: mask.radius,
        backgroundColor: theme.mask,
        backgroundImage: `repeating-linear-gradient(135deg, ${theme.maskHatch} 0 5px, ${theme.mask} 6px 19px, ${theme.maskHatch} 20px)`,
      }}
    />
    {mask.label ? (
      <div
        style={{
          ...tag(theme),
          letterSpacing: 0,
          position: 'absolute',
          left: mask.label.x,
          top: mask.label.y,
          width: mask.label.w,
          height: mask.label.h,
          borderRadius: 6,
          backgroundColor: theme.tones.paper.ground,
          color: theme.tones.paper.ink,
          fontSize: mask.label.size,
          lineHeight: `${mask.label.h}px`,
          textAlign: 'center',
          whiteSpace: 'pre',
        }}
      >
        {mask.label.text}
      </div>
    ) : null}
  </>
);

/**
 * The picture under the pose. When the chosen range of a capture is shorter
 * than the scene, the last frame is frozen rather than looped or sped up: the
 * viewer is being shown evidence, and repeating it would misrepresent it.
 */
const MediaContent: React.FC<{
  readonly media: MediaLayer;
  readonly sceneDurationInFrames: number;
}> = ({media, sceneDurationInFrames}) => {
  if (media.kind === 'image') {
    return (
      <Img
        src={staticFile(media.src)}
        style={{width: media.width, height: media.height, display: 'block'}}
      />
    );
  }

  const play = Math.max(1, Math.min(media.playDurationInFrames, sceneDurationInFrames));
  const hold = Math.max(0, sceneDurationInFrames - play);

  return (
    <>
      <Sequence durationInFrames={play} layout="none">
        <Video
          src={staticFile(media.src)}
          trimBefore={media.trimBefore}
          trimAfter={media.trimBefore + play}
          muted
          style={{width: media.width, height: media.height, display: 'block'}}
        />
      </Sequence>
      {hold > 0 ? (
        <Sequence from={play} durationInFrames={hold} layout="none">
          <Freeze frame={play - 1}>
            <Video
              src={staticFile(media.src)}
              trimBefore={media.trimBefore}
              trimAfter={media.trimBefore + play}
              muted
              style={{width: media.width, height: media.height, display: 'block'}}
            />
          </Freeze>
        </Sequence>
      ) : null}
    </>
  );
};

const CORNERS = [
  {left: 0, top: 0, rotate: '0deg'},
  {right: 0, top: 0, rotate: '90deg'},
  {right: 0, bottom: 0, rotate: '180deg'},
  {left: 0, bottom: 0, rotate: '270deg'},
] as const;

/** Viewfinder brackets that lock onto the focus, then let go of it. */
const Viewfinder: React.FC<{readonly rect: Rect; readonly theme: Theme}> = ({rect, theme}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const locked = pop(frame, fps, 5);
  const released = ramp(frame, [40, 46], [0, 1]);
  const grow = 70 * (1 - locked) - 12 * released;
  const length = 78 * (1 - released);

  if (length <= 0) {
    return null;
  }
  return (
    <div
      style={{
        position: 'absolute',
        left: rect.x - grow,
        top: rect.y - grow,
        width: rect.w + 2 * grow,
        height: rect.h + 2 * grow,
      }}
    >
      {CORNERS.map((corner) => (
        <svg
          key={corner.rotate}
          width={78}
          height={78}
          style={{position: 'absolute', ...corner}}
        >
          <path d={`M5 ${length}V5H${length}`} fill="none" stroke={theme.background} strokeWidth={16} />
          <path d={`M5 ${length}V5H${length}`} fill="none" stroke={theme.accentText} strokeWidth={9} />
        </svg>
      ))}
    </div>
  );
};

/** Frames the pointer takes to reach a click, and how early it gets there. */
const TRAVEL = 22;
const SETTLE = 3;

/**
 * The one pointer of a scene: it glides in, visits every click in order, and
 * steps aside after the last one so it does not sit on what it just changed.
 */
const Pointer: React.FC<{
  readonly clicks: readonly Click[];
  readonly theme: Theme;
}> = ({clicks, theme}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const first = clicks[0];
  const last = clicks[clicks.length - 1];
  const glide = (delay: number): number =>
    spring({frame, fps, config: {damping: 200}, durationInFrames: TRAVEL, delay: Math.max(0, delay)});

  let x = first.x + 150;
  let y = first.y + 230;
  let squeeze = 1;
  for (const click of clicks) {
    const moved = glide(click.at - TRAVEL - SETTLE);
    x += (click.x - x) * moved;
    y += (click.y - y) * moved;
    const since = frame - click.at;
    if (since >= -3 && since <= 8) {
      squeeze = interpolate(since, [-3, 1, 8], [1, 0.8, 1]);
    }
  }
  const away = glide(last.at + 12);
  x += 46 * away;
  y += 58 * away;

  return (
    <>
      {clicks.map((click, index) => (
        // eslint-disable-next-line react/no-array-index-key
        <Ripple key={`ripple-${index}`} click={click} theme={theme} />
      ))}
      <svg
        width={92}
        height={92}
        viewBox="0 0 24 24"
        style={{
          position: 'absolute',
          // The tip of the arrow, not its bounding box, is what points.
          left: x - 15,
          top: y - 8,
          transformOrigin: '15px 8px',
          filter: `drop-shadow(5px 7px 0 ${theme.background}66)`,
          scale: String(squeeze),
        }}
      >
        <path d="M4 2 L4 19 L8.6 14.6 L11.4 21 L14.4 19.7 L11.6 13.6 L18 13.3 Z" fill={theme.accentText} stroke={theme.background} strokeWidth={1.3} strokeLinejoin="round" />
      </svg>
    </>
  );
};

/** Two rings that leave the click point, one a beat behind the other. */
const Ripple: React.FC<{readonly click: Click; readonly theme: Theme}> = ({click, theme}) => {
  const frame = useCurrentFrame();

  return (
    <>
      {[0, 5].map((delay) => {
        const progress = interpolate(frame, [click.at + delay, click.at + delay + 18], [0, 1], {
          extrapolateLeft: 'clamp',
          extrapolateRight: 'clamp',
        });
        return (
          <div
            key={`ring-${delay}`}
            style={{
              position: 'absolute',
              left: click.x - 60,
              top: click.y - 60,
              width: 120,
              height: 120,
              borderRadius: 999,
              border: `5px solid ${theme.accentText}`,
              backgroundColor: `${theme.accentText}33`,
              opacity: progress > 0 && progress < 1 ? 1 - progress : 0,
              scale: interpolate(progress, [0, 1], [0.25, 1.4], {output: 'perceptual-scale'}),
            }}
          />
        );
      })}
    </>
  );
};

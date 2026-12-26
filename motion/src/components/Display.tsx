import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {face} from '../fonts';
import {pop, slide} from '../lib/beat';
import type {HeadlineBlock, Printed, Run, Theme, Tone} from '../props';

/** Letter-spacing of everything set in the display face, in ems. */
export const TRACKING = -0.02;

/**
 * One line of title type; the accent word switches to the style's accent face.
 * Where that is the title's own face, `word` is the colour that sets it apart.
 */
export const Line: React.FC<{
  readonly runs: readonly Run[];
  readonly size: number;
  readonly lineHeight: number;
  readonly colour: string;
  readonly word?: string;
  readonly theme: Theme;
}> = ({runs, size, lineHeight, colour, word, theme}) => (
  <div
    style={{
      ...face(theme, theme.type.title.role),
      fontSize: size * theme.type.title.scale,
      lineHeight: `${lineHeight}px`,
      height: lineHeight,
      letterSpacing: `${TRACKING}em`,
      color: colour,
      whiteSpace: 'pre',
    }}
  >
    {runs.map((run, index) => (
      // eslint-disable-next-line react/no-array-index-key
      <React.Fragment key={index}>
        {index > 0 ? ' ' : null}
        {run.accent ? (
          <span
            style={{
              ...face(theme, theme.type.accent.role),
              fontSize: size * theme.type.accent.scale,
              color: theme.type.accent.role === theme.type.title.role ? word : undefined,
            }}
          >
            {run.text}
          </span>
        ) : (
          run.text
        )}
      </React.Fragment>
    ))}
  </div>
);

/**
 * The hook's headline: one strip of tape per line, slapped on one after the
 * other at slightly different angles.
 */
export const Headline: React.FC<{readonly block: HeadlineBlock; readonly theme: Theme}> = ({
  block,
  theme,
}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();

  if (frame < block.at || frame >= block.until + 5) {
    return null;
  }
  const {ground, ink, word} = theme.tones[block.tone];
  const gone = Math.max(0, frame - block.until) / 5;

  return (
    <div style={{position: 'absolute', left: block.rect.x, top: block.rect.y, width: block.rect.w}}>
      {block.lines.map((runs, index) => {
        // Readable at frame 0, which TikTok shows as the preview: an opening
        // headline is there from the start and only settles.
        const landed = block.at === 0 ? 1 + 0.12 * Math.exp(-frame / 3) : pop(frame, fps, block.at + index * 3);
        const angle = index % 2 === 0 ? -1.6 : 1.1;
        return (
          <div
            // eslint-disable-next-line react/no-array-index-key
            key={index}
            style={{
              width: 'fit-content',
              marginBottom: 10,
              padding: `${block.paddingY}px ${block.paddingX}px`,
              backgroundColor: ground,
              boxShadow: `7px 8px 0 0 ${theme.tones.ink.ground}${block.tone === 'ink' ? '00' : ''}`,
              transformOrigin: '0% 50%',
              translate: `${-gone * gone * 1200}px 0px`,
              rotate: `${angle + (1 - landed) * -9}deg`,
              scale: String(0.55 + 0.45 * landed),
            }}
          >
            <Line runs={runs} size={block.size} lineHeight={block.lineHeight} colour={ink} word={word} theme={theme} />
          </div>
        );
      })}
    </div>
  );
};

/** The marker behind a title's accent word, and the word on it. */
export const markerFor = (theme: Theme, tone: Tone): Printed =>
  // On the accent itself a slab of paper stands out whichever way it is inked.
  tone === 'volt' ? theme.tones.paper : theme.tones[tone].highlight;

/** Title lines rising out of their own baseline, one after the other. */
export const Rising: React.FC<{
  readonly lines: readonly (readonly Run[])[];
  readonly size: number;
  readonly lineHeight: number;
  readonly colour: string;
  readonly marker: Printed;
  readonly theme: Theme;
  readonly delay: number;
  /** The strip each line is printed on, over a photograph. */
  readonly strip?: string;
}> = ({lines, size, lineHeight, colour, marker, theme, delay, strip}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();

  return (
    <>
      {lines.map((runs, index) => {
        const landed = slide(frame, fps, delay + index * 4);
        const swept = slide(frame, fps, delay + 9 + index * 4);
        return (
          <div
            // eslint-disable-next-line react/no-array-index-key
            key={index}
            style={{
              height: lineHeight,
              overflow: 'clip',
              overflowClipMargin: strip ? 0 : size * 0.14,
              width: 'fit-content',
              ...(strip
                ? {
                    boxSizing: 'border-box',
                    padding: `${size * 0.05}px ${size * 0.16}px 0`,
                    backgroundColor: strip,
                    rotate: `${index % 2 === 0 ? -1.2 : 0.8}deg`,
                    clipPath: `inset(0 ${(1 - Math.min(1, slide(frame, fps, delay - 3 + index * 4))) * 100}% 0 0)`,
                  }
                : {}),
            }}
          >
            <div
              style={{
                display: 'flex',
                columnGap: `${0.2 * size}px`,
                translate: `0px ${(1 - landed) * lineHeight * 1.3}px`,
                rotate: `${(1 - landed) * 5}deg`,
                transformOrigin: '0% 100%',
              }}
            >
              {runs.map((run, word) => (
                <div
                  // eslint-disable-next-line react/no-array-index-key
                  key={word}
                  style={{position: 'relative'}}
                >
                  {run.accent ? (
                    <div
                      style={{
                        position: 'absolute',
                        inset: `${lineHeight * 0.1}px ${-size * 0.08}px ${lineHeight * 0.02}px`,
                        backgroundColor: marker.ground,
                        rotate: '-2deg',
                        transformOrigin: '0% 50%',
                        scale: `${swept} 1`,
                      }}
                    />
                  ) : null}
                  <div style={{position: 'relative'}}>
                    <Line
                      runs={[run]}
                      size={size}
                      lineHeight={lineHeight}
                      colour={run.accent && swept > 0.5 ? marker.ink : colour}
                      theme={theme}
                    />
                  </div>
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </>
  );
};

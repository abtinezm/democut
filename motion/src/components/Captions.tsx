import React from 'react';
import {Sequence, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {face} from '../fonts';
import {pop as popIn} from '../lib/beat';
import type {CaptionPop, CaptionStyle, Column, MotionProps, Theme, Tone, Word} from '../props';
import {kitOf} from '../looks';
import {TRACKING} from './Display';

/**
 * The highlight block reaches WORD_PADDING past its word on each side, and
 * WORD_GAP then separates it from the next word. Together they are the word
 * space, in ems; `democut/stage.py` measures a line with the same two numbers.
 */
const WORD_PADDING = 0.13;
const WORD_GAP = 0.1;

/** Frames around a change of ground during which a pop carries its own. */
const CROSSING = 7;

/**
 * One to three words at a time, in their own band under the proof. The pops,
 * their sizes and their word timings come from Python, which writes the SRT
 * from the same words, so the two can never disagree.
 */
export const Captions: React.FC<{
  readonly pops: readonly CaptionPop[];
  readonly theme: Theme;
  readonly layout: MotionProps['caption'];
  readonly column: Column;
}> = ({pops, theme, layout, column}) => {
  const Drawn = kitOf(theme)?.Caption ?? Pop;

  return (
    <>
      {pops.map((item, index) => (
        <Sequence
          key={`${item.scene}-${item.from}`}
          from={item.from}
          durationInFrames={item.durationInFrames}
          layout="none"
          name={`Caption ${index + 1}`}
        >
          <Drawn item={item} theme={theme} layout={layout} column={column} />
        </Sequence>
      ))}
    </>
  );
};

const Pop: React.FC<{
  readonly item: CaptionPop;
  readonly theme: Theme;
  readonly layout: MotionProps['caption'];
  readonly column: Column;
}> = ({item, theme, layout, column}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const landed = popIn(frame + 1, fps);
  const {tone} = [...item.tones].reverse().find(({at}) => item.from + frame >= at) ?? item.tones[0];
  // While the blade or the whip is still crossing, two grounds share the band.
  const crossing = item.tones.slice(1).some(({at}) => Math.abs(item.from + frame - at) <= CROSSING);

  // A coloured word needs a ground it can be coloured on: elsewhere the pop
  // brings its own strip of ink.
  const plain = layout.style === 'couleur' && theme.tones[tone].word === theme.tones[tone].ink;
  const printed: Tone = plain ? 'ink' : tone;

  return (
    <div
      style={{
        position: 'absolute',
        left: column.x,
        width: column.w,
        top: layout.top,
        height: layout.lineHeight,
        display: 'flex',
        justifyContent: 'center',
        scale: String(interpolate(landed, [0, 1], [0.72, 1])),
        translate: `0px ${interpolate(landed, [0, 1], [26, 0])}px`,
      }}
    >
      <div
        style={{
          display: 'flex',
          columnGap: Math.round(item.size * WORD_GAP),
          borderRadius: 8,
          backgroundColor: crossing || plain ? theme.tones[printed].ground : undefined,
        }}
      >
        {item.words.map((word, index) => (
          <Spoken
            // eslint-disable-next-line react/no-array-index-key
            key={index}
            word={word}
            start={item.from}
            size={item.size}
            lineHeight={layout.lineHeight}
            tone={printed}
            style={layout.style}
            theme={theme}
          />
        ))}
      </div>
    </div>
  );
};

const Spoken: React.FC<{
  readonly word: Word;
  readonly start: number;
  readonly size: number;
  readonly lineHeight: number;
  readonly tone: Tone;
  readonly style: CaptionStyle;
  readonly theme: Theme;
}> = ({word, start, size, lineHeight, tone, style, theme}) => {
  const frame = useCurrentFrame() + start;
  const {fps} = useVideoConfig();
  const active = frame >= word.from && frame < word.to;
  const hop = popIn(frame, fps, word.from);
  const {ink, word: coloured, highlight} = theme.tones[tone];
  const spoken = {surligne: highlight.ink, souligne: ink, couleur: coloured}[style];

  return (
    <div
      style={{
        position: 'relative',
        height: lineHeight,
        padding: `0 ${Math.round(size * WORD_PADDING)}px`,
        translate: active ? `0px ${interpolate(hop, [0, 1], [-7, 0])}px` : undefined,
      }}
    >
      {active && style === 'surligne' ? (
        <div
          style={{
            position: 'absolute',
            inset: '2px 0px 0px',
            backgroundColor: highlight.ground,
            borderRadius: 8,
            rotate: '-2deg',
            // Lands from slightly oversize: the word's ink is already the block's,
            // so a block narrower than its word would swallow the outer letters.
            scale: `${interpolate(hop, [0, 1], [1.05, 1])} 1`,
          }}
        />
      ) : null}
      {active && style === 'souligne' ? (
        <div
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            bottom: 0,
            height: Math.round(size * 0.13),
            backgroundColor: coloured,
            borderRadius: 4,
            transformOrigin: '0% 50%',
            scale: `${interpolate(hop, [0, 1], [0.3, 1])} 1`,
          }}
        />
      ) : null}
      <div
        style={{
          ...face(theme, 'display'),
          position: 'relative',
          fontSize: size,
          lineHeight: `${lineHeight}px`,
          letterSpacing: `${TRACKING}em`,
          whiteSpace: 'pre',
          color: active ? spoken : ink,
        }}
      >
        {word.text}
      </div>
    </div>
  );
};

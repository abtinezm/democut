import React from 'react';
import {interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {Proof} from '../components/Proof';
import {face} from '../fonts';
import {slide} from '../lib/beat';
import {kitOf} from '../looks';
import type {TerminalRow, TerminalScene as TerminalSceneProps, Theme} from '../props';

/** Characters typed per frame: fast human typing. Mirrored in `stage.py`. */
const TYPING = 2.2;

/**
 * A terminal set for a phone. Commands are typed behind a caret, output lines
 * are thrown in from the left, and a result is swept with the marker.
 */
export const TerminalScene: React.FC<{
  readonly scene: TerminalSceneProps;
  readonly theme: Theme;
  readonly edge: string;
}> = ({scene, theme, edge}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  // The block follows the lowest revealed row, once the transcript is taller
  // than the window: a step per row, sprung, not a constant crawl.
  const scroll = scene.rows.reduce((sum, row) => {
    const target = Math.max(0, row.top + row.height - scene.innerHeight);
    const before = Math.max(0, row.top - scene.innerHeight);
    return sum + (target - before) * slide(frame, fps, row.at);
  }, 0);

  return (
    <Proof scene={scene} theme={theme} edge={edge} background={theme.terminalBackground}>
      <div
        style={{
          position: 'absolute',
          left: scene.paddingX,
          top: scene.paddingY,
          right: scene.paddingX,
          translate: `0px ${-scroll}px`,
        }}
      >
        {scene.rows.map((row, index) =>
          frame < row.at ? null : (
            <Row
              // eslint-disable-next-line react/no-array-index-key
              key={index}
              row={row}
              theme={theme}
              last={scene.rows[index + 1] === undefined || frame < scene.rows[index + 1].at}
            />
          ),
        )}
      </div>
    </Proof>
  );
};

const Row: React.FC<{
  readonly row: TerminalRow;
  readonly theme: Theme;
  readonly last: boolean;
}> = ({row, theme, last}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const {size: fontSize, height: lineHeight} = row;
  const typed = row.typed
    ? Math.max(0, Math.min(row.text.length, Math.round((frame - row.at) * TYPING)))
    : row.text.length;
  const landed = slide(frame + 1, fps, row.at);
  const swept = Math.min(1, slide(frame, fps, row.at + 4));
  const result = row.kind === 'result';
  const colour = row.kind === 'command' ? theme.terminalCommand : theme.terminalText;
  const text: React.CSSProperties = {
    ...face(theme, row.kind === 'output' ? 'mono' : 'mono_bold'),
    fontSize,
    lineHeight: `${lineHeight}px`,
    whiteSpace: 'pre',
  };
  const prompt = row.kind === 'command' && row.text.startsWith('$ ');

  return (
    <div
      style={{
        position: 'absolute',
        left: 0,
        top: row.top,
        height: lineHeight,
        display: 'flex',
        alignItems: 'center',
        translate: row.typed ? undefined : `${interpolate(landed, [0, 1], [-90, 0])}px 0px`,
      }}
    >
      <span style={{...text, color: colour}}>
        {prompt ? <span style={{color: theme.terminalPrompt ?? theme.tones.ink.mark}}>{row.text.slice(0, Math.min(1, typed))}</span> : null}
        {row.text.slice(prompt ? 1 : 0, Math.max(prompt ? 1 : 0, typed))}
      </span>
      {result ? (
        // The marker carries its own copy of the text in ink, so the sweep
        // inverts each letter exactly where the block has reached.
        <span
          style={{
            ...text,
            position: 'absolute',
            left: -10,
            top: lineHeight * 0.06,
            height: lineHeight * 0.88,
            lineHeight: `${lineHeight * 0.88}px`,
            padding: '0 10px',
            color: theme.terminalResult.ink,
            backgroundColor: theme.terminalResult.ground,
            clipPath: `inset(0 ${(1 - swept) * 100}% 0 0)`,
            ...kitOf(theme)?.result?.(theme),
          }}
        >
          {row.text}
        </span>
      ) : null}
      {last && !result ? (
        <span
          style={{
            width: Math.round(fontSize * 0.56),
            height: Math.round(fontSize * 1.02),
            marginLeft: 6,
            backgroundColor: theme.terminalPrompt ?? theme.tones.ink.mark,
            visibility: typed < row.text.length || Math.floor(frame / 8) % 2 === 0 ? 'visible' : 'hidden',
          }}
        />
      ) : null}
    </div>
  );
};

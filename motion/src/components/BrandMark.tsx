import React from 'react';
import {Img, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {face} from '../fonts';
import {pop} from '../lib/beat';
import type {BrandMark as Mark, Theme} from '../props';

/** Somebody else's logo: whole, in its own colours, never tilted nor tinted. */
export const BrandMark: React.FC<{readonly mark: Mark; readonly theme: Theme; readonly ink: string}> = ({mark, theme, ink}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const {rect} = mark;

  if (frame < mark.at) {
    return null;
  }
  return (
    <div
      style={{
        position: 'absolute',
        left: rect.x,
        top: rect.y,
        width: rect.w,
        height: rect.h,
        boxSizing: 'border-box',
        padding: mark.pad,
        backgroundColor: mark.plate ?? undefined,
        scale: String(0.9 + 0.1 * pop(frame, fps, mark.at)),
        transformOrigin: '0% 50%',
      }}
    >
      {mark.src ? (
        <Img src={staticFile(mark.src)} style={{width: '100%', height: '100%', objectFit: 'contain', display: 'block'}} />
      ) : (
        <span style={{...face(theme, 'display'), fontSize: mark.size, lineHeight: `${rect.h}px`, color: ink, whiteSpace: 'nowrap'}}>{mark.text}</span>
      )}
    </div>
  );
};

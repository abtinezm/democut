import React from 'react';
import {Img, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {face, tag} from '../fonts';
import {pop, ramp} from '../lib/beat';
import {contrast, luma} from '../lib/colour';
import {kitOf} from '../looks';
import type {
  CounterOverlay,
  EmojiOverlay,
  ImageOverlay,
  LogoOverlay,
  Overlay,
  StickerOverlay,
  Theme,
  Tone,
} from '../props';

/** Frames a sticker takes to be peeled off again. */
const PEEL = 5;
/** Width of the die-cut paper edge around a sticker. */
const EDGE = 11;

/**
 * Everything stuck on top of the picture. Python has already measured each
 * one, found the slot that hides the least of the proof, and timed it; what
 * happens here is how it lands, how it breathes, and how it is peeled off.
 */
export const Overlays: React.FC<{
  readonly overlays: readonly Overlay[];
  readonly theme: Theme;
}> = ({overlays, theme}) => {
  const frame = useCurrentFrame();

  return (
    <>
      {overlays.map((overlay, index) =>
        frame >= overlay.at && frame < overlay.until + PEEL ? (
          <Stuck
            // eslint-disable-next-line react/no-array-index-key
            key={index}
            overlay={overlay}
            theme={theme}
            seed={index}
          />
        ) : null,
      )}
    </>
  );
};

const Stuck: React.FC<{
  readonly overlay: Overlay;
  readonly theme: Theme;
  readonly seed: number;
}> = ({overlay, theme, seed}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const since = frame - overlay.at;
  const peel = ramp(frame, [overlay.until, overlay.until + PEEL], [0, 1]) ** 2;
  // Hand-placed things are never quite still.
  const wobble = Math.sin((since + seed * 9) / 7) * theme.energy;

  if (overlay.kind === 'image' && overlay.mode === 'insert') {
    return <Insert overlay={overlay} theme={theme} />;
  }

  const kit = kitOf(theme);
  if (kit) {
    return (
      <div
        style={{
          position: 'absolute',
          left: overlay.box.x,
          top: overlay.box.y,
          width: overlay.box.w,
          height: overlay.box.h,
          ...kit.stick(since, overlay.until - frame, overlay, theme),
        }}
      >
        <Face overlay={overlay} theme={theme} since={since} />
      </div>
    );
  }

  const slam = overlay.kind === 'sticker' && overlay.shape === 'stamp';
  const landed = pop(since + 1, fps);
  // A stamp comes down onto the page; everything else pops up from it.
  const entry = slam
    ? interpolate(since, [0, 3, 5, 9], [2.3, 0.9, 1.05, 1], {extrapolateRight: 'clamp'})
    : landed;
  const spin = slam
    ? interpolate(since, [0, 3, 6], [-9, 2, 0], {extrapolateRight: 'clamp'})
    : (1 - landed) * (overlay.kind === 'sticker' && overlay.shape === 'burst' ? -120 : -26);
  const sway = overlay.kind === 'emoji' ? 7 * wobble : 1.1 * wobble;

  return (
    <div
      style={{
        position: 'absolute',
        left: overlay.box.x,
        top: overlay.box.y,
        width: overlay.box.w,
        height: overlay.box.h,
        rotate: `${overlay.rotate + spin + sway}deg`,
        scale: String(Math.max(0, entry * (1 - peel))),
        translate: overlay.kind === 'emoji' ? `0px ${6 * Math.cos(since / 5)}px` : undefined,
      }}
    >
      <Face overlay={overlay} theme={theme} since={since} />
    </div>
  );
};

const Face: React.FC<{
  readonly overlay: Overlay;
  readonly theme: Theme;
  readonly since: number;
}> = ({overlay, theme, since}) => {
  const kit = kitOf(theme);
  switch (overlay.kind) {
    case 'sticker':
      return kit ? <kit.Sticker sticker={overlay} theme={theme} since={since} /> : <Sticker sticker={overlay} theme={theme} since={since} />;
    case 'emoji':
      return <Emoji emoji={overlay} theme={theme} />;
    case 'image':
      return overlay.mode === 'cutout' ? (
        <Img
          src={staticFile(overlay.src)}
          style={{width: '100%', height: '100%', objectFit: 'contain', filter: `drop-shadow(0 14px 0 ${theme.tones.ink.ground}48)`}}
        />
      ) : (
        <Print print={overlay} theme={theme} />
      );
    case 'logo':
      return <Logo logo={overlay} theme={theme} />;
    case 'counter':
      return <Counter counter={overlay} theme={theme} since={since} />;
    default:
      return null;
  }
};

const Words: React.FC<{
  readonly lines: readonly string[];
  readonly size: number;
  readonly colour: string;
  readonly theme: Theme;
}> = ({lines, size, colour, theme}) => (
  <div
    style={{
      ...tag(theme),
      position: 'relative',
      fontSize: size,
      lineHeight: `${Math.round(size * 0.98)}px`,
      color: colour,
      textAlign: 'center',
      whiteSpace: 'pre',
    }}
  >
    {lines.map((line) => (
      <div key={line}>{line}</div>
    ))}
  </div>
);

const centred: React.CSSProperties = {
  position: 'absolute',
  inset: 0,
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
};

/** A 16-point star, in the unit box. */
const STAR = Array.from({length: 32}, (_, index) => {
  const radius = index % 2 === 0 ? 0.5 : 0.425;
  const angle = (index / 32) * 2 * Math.PI;
  return `${(50 + 100 * radius * Math.cos(angle)).toFixed(2)}% ${(50 + 100 * radius * Math.sin(angle)).toFixed(2)}%`;
}).join(', ');

/** The torn ends of a length of tape. */
const TEETH = 7;
const TAPE = [
  ...Array.from({length: TEETH + 1}, (_, index) => `${index % 2 === 0 ? 0 : 14}px ${(index / TEETH) * 100}%`).reverse(),
  ...Array.from({length: TEETH + 1}, (_, index) => `calc(100% - ${index % 2 === 0 ? 14 : 0}px) ${(index / TEETH) * 100}%`),
].join(', ');

const Sticker: React.FC<{
  readonly sticker: StickerOverlay;
  readonly theme: Theme;
  readonly since: number;
}> = ({sticker, theme, since}) => {
  const {ground, ink} = theme.tones[sticker.tone];
  const paper = theme.tones[sticker.tone === 'paper' ? 'ink' : 'paper'].ground;
  const shadow = `${theme.tones.ink.ground}66`;

  if (sticker.shape === 'burst') {
    return (
      <>
        <div style={{...centred, inset: `10px -10px -14px 6px`, backgroundColor: shadow, clipPath: `polygon(${STAR})`, rotate: `${since / 3}deg`}} />
        <div style={{...centred, inset: -EDGE, backgroundColor: paper, clipPath: `polygon(${STAR})`, rotate: `${since / 3}deg`}} />
        <div style={{...centred, backgroundColor: ground, clipPath: `polygon(${STAR})`, rotate: `${since / 3}deg`}} />
        <div style={centred}>
          <Words lines={sticker.lines} size={sticker.size} colour={ink} theme={theme} />
        </div>
      </>
    );
  }

  if (sticker.shape === 'tape') {
    return (
      <>
        <div style={{...centred, inset: '9px -7px -9px 7px', backgroundColor: shadow, clipPath: `polygon(${TAPE})`}} />
        <div style={{...centred, backgroundColor: ground, clipPath: `polygon(${TAPE})`}}>
          <Words lines={sticker.lines} size={sticker.size} colour={ink} theme={theme} />
        </div>
      </>
    );
  }

  return (
    <div
      style={{
        ...centred,
        backgroundColor: ground,
        borderRadius: 16,
        boxShadow: `0 0 0 ${EDGE}px ${paper}, 12px 16px 0 ${EDGE}px ${shadow}`,
      }}
    >
      {/* The inner rule is what makes it a stamp rather than a button. */}
      <div style={{position: 'absolute', inset: 9, borderRadius: 9, border: `5px solid ${ink}`}} />
      <Words lines={sticker.lines} size={sticker.size} colour={ink} theme={theme} />
    </div>
  );
};

const Emoji: React.FC<{readonly emoji: EmojiOverlay; readonly theme: Theme}> = ({emoji, theme}) => {
  const paper = theme.tones.paper.ground;
  const cut = [
    [7, 0],
    [-7, 0],
    [0, 7],
    [0, -7],
  ]
    .map(([x, y]) => `drop-shadow(${x}px ${y}px 0 ${paper})`)
    .join(' ');

  return (
    <Img
      src={staticFile(emoji.src)}
      style={{
        width: emoji.box.w,
        height: emoji.box.h,
        filter: `${cut} drop-shadow(9px 12px 0 ${theme.tones.ink.ground}66)`,
      }}
    />
  );
};

/**
 * A web photo, put through the house press: one ink, one paper, visible dots.
 * It keeps a stock picture from looking like one.
 */
export const Halftone: React.FC<{
  readonly src: string;
  readonly theme: Theme;
  readonly tone: Tone;
  readonly align?: 'left' | 'center' | 'right';
}> = ({src, theme, tone, align = 'center'}) => {
  const {ground, ink} = theme.tones[tone];
  // Ink darkens a bright ground; on a dark one it is the paper that prints.
  const dark = luma(ink) > luma(ground);

  return (
    <div style={{position: 'absolute', inset: 0, backgroundColor: ground, isolation: 'isolate', overflow: 'hidden'}}>
      <Img
        src={staticFile(src)}
        style={{
          position: 'absolute',
          width: '100%',
          height: '100%',
          objectFit: 'cover',
          objectPosition: `${align} center`,
          filter: `grayscale(1) contrast(1.45) brightness(${luma(ground) < 0.12 ? 0.55 : 1.12})`,
          mixBlendMode: dark ? 'screen' : 'multiply',
        }}
      />
      <div
        style={{
          position: 'absolute',
          inset: 0,
          backgroundImage: `radial-gradient(${ink} 26%, transparent 30%)`,
          backgroundSize: '9px 9px',
          opacity: 0.22,
          rotate: '28deg',
          scale: '1.6',
        }}
      />
    </div>
  );
};

/** The product's own picture. All of it stays visible; the room left is the picture itself, blurred. */
const Official: React.FC<{readonly src: string; readonly room?: number}> = ({src, room = 0}) => (
  <div style={{position: 'absolute', inset: 0, overflow: 'hidden'}}>
    <Img
      src={staticFile(src)}
      style={{position: 'absolute', width: '100%', height: '100%', objectFit: 'cover', scale: '1.3', filter: 'blur(38px)'}}
    />
    <Img
      src={staticFile(src)}
      style={{position: 'absolute', left: room, right: room, width: `calc(100% - ${2 * room}px)`, height: '100%', objectFit: 'contain'}}
    />
  </div>
);

const Print: React.FC<{readonly print: ImageOverlay; readonly theme: Theme}> = ({print, theme}) => (
  <div
    style={{
      ...centred,
      backgroundColor: theme.tones.paper.ground,
      boxShadow: `12px 16px 0 0 ${theme.tones.ink.ground}66`,
      ...kitOf(theme)?.card(theme),
    }}
  >
    <div style={{position: 'absolute', inset: `16px 16px ${print.lines.length > 0 ? print.size * 1.5 : 16}px`}}>
      {print.colour ? <Official src={print.src} /> : <Halftone src={print.src} theme={theme} tone={print.tone} />}
    </div>
    {print.lines.length > 0 ? (
      <div style={{position: 'absolute', left: 0, right: 0, bottom: print.size * 0.26}}>
        <Words lines={print.lines} size={print.size} colour={theme.tones.paper.ink} theme={theme} />
      </div>
    ) : null}
  </div>
);

/** The meme insert: the photo takes the whole window for less than a second. */
const Insert: React.FC<{readonly overlay: ImageOverlay; readonly theme: Theme}> = ({overlay, theme}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const since = frame - overlay.at;

  if (frame >= overlay.until) {
    return null;
  }
  // Two hard zoom steps, the way a meme is cut in.
  const step = overlay.colour ? (since < 4 ? 1.3 - since * 0.07 : 1.02) : since < 11 ? 1.04 : 1.22;
  const landed = pop(since + 2, fps);
  const {ground, ink} = theme.tones[overlay.tone];
  // The words sit on the look's own ground: the colour of the photo that reads best there.
  const plate = theme.tones.ink.ground;
  const words = contrast(ink, plate) >= contrast(ground, plate) ? ink : ground;

  return (
    <div
      style={{
        position: 'absolute',
        left: overlay.box.x,
        top: overlay.box.y,
        width: overlay.box.w,
        height: overlay.box.h,
        overflow: 'hidden',
        backgroundColor: theme.tones.ink.ground,
      }}
    >
      <div style={{position: 'absolute', inset: 0, scale: String(step + since * 0.004), rotate: since < 11 ? '-1.5deg' : '1.5deg'}}>
        {overlay.colour ? (
          <Official src={overlay.src} />
        ) : (
          <Halftone src={overlay.src} theme={theme} tone={overlay.tone} align={overlay.align} />
        )}
      </div>
      {overlay.lines.length > 0 ? (
        <div style={{...centred, alignItems: 'flex-end', paddingBottom: 90}}>
          <div style={{rotate: '-3deg', scale: String(landed)}}>
            {overlay.lines.map((line, index) => (
              <div
                key={line}
                style={{
                  width: 'fit-content',
                  margin: `0 auto ${index === overlay.lines.length - 1 ? 0 : 8}px`,
                  padding: `${overlay.size * 0.06}px ${overlay.size * 0.24}px`,
                  backgroundColor: plate,
                }}
              >
                <Words lines={[line]} size={overlay.size} colour={words} theme={theme} />
              </div>
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
};

const Logo: React.FC<{readonly logo: LogoOverlay; readonly theme: Theme}> = ({logo, theme}) => {
  const {ground, ink} = theme.tones.paper;
  const mark = logo.box.h - 56;

  return (
    <div
      style={{
        ...centred,
        columnGap: 22,
        borderRadius: 26,
        boxShadow: `12px 16px 0 0 ${theme.tones.ink.ground}66`,
        ...kitOf(theme)?.card(theme),
        // A logo keeps the ground it was drawn for.
        backgroundColor: ground,
        color: ink,
      }}
    >
      <Img src={staticFile(logo.src)} style={{width: mark, height: mark}} />
      {logo.label ? (
        <span style={{...face(theme, 'label'), fontSize: logo.size, color: ink, whiteSpace: 'pre'}}>{logo.label}</span>
      ) : null}
    </div>
  );
};

/** French grouping, matching `overlays.format_number`. */
const grouped = (value: number, decimals: number): string => {
  const [whole, rest] = value.toFixed(decimals).split('.');
  const spaced = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  return rest ? `${spaced},${rest}` : spaced;
};

const Counter: React.FC<{
  readonly counter: CounterOverlay;
  readonly theme: Theme;
  readonly since: number;
}> = ({counter, theme, since}) => {
  const {ground, ink} = theme.tones.volt;
  const dressed = kitOf(theme)?.card(theme);
  const colour = dressed?.color ?? ink;
  const run = 1 - (1 - ramp(since, [2, 18], [0, 1])) ** 3;
  const value = counter.from + (counter.value - counter.from) * run;
  const hit = since >= 18 ? 1 + 0.12 * Math.exp(-(since - 18) / 3) : 1;

  return (
    <div
      style={{
        ...centred,
        flexDirection: 'column',
        backgroundColor: ground,
        borderRadius: 20,
        boxShadow: `0 0 0 ${EDGE}px ${theme.tones.paper.ground}, 12px 16px 0 ${EDGE}px ${theme.tones.ink.ground}66`,
        ...dressed,
      }}
    >
      <div
        style={{
          ...face(theme, 'display'),
          fontSize: counter.size,
          lineHeight: `${Math.round(counter.size * 0.86)}px`,
          letterSpacing: `${theme.look?.tracking ?? -0.04}em`,
          fontVariantNumeric: 'tabular-nums',
          color: colour,
          whiteSpace: 'pre',
          scale: String(hit),
        }}
      >
        {counter.prefix}
        {grouped(value, counter.decimals)}
        {counter.suffix}
      </div>
      {counter.label ? (
        <div style={{...tag(theme), fontSize: counter.labelSize, lineHeight: 1.1, color: colour, whiteSpace: 'pre'}}>
          {counter.label}
        </div>
      ) : null}
    </div>
  );
};

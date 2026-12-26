import {loadFont} from '@remotion/fonts';
import type {CSSProperties} from 'react';
import {staticFile} from 'remotion';
import house from './house.json';
import type {FontFace, LookFontRole, Theme} from './props';

/** What the props cannot say about a face: how its glyphs are shaped. */
const SHAPING: Readonly<Partial<Record<LookFontRole, CSSProperties>>> = {
  display: {fontKerning: 'normal'},
  // Measured letter by letter, and read at a glance: a pixel "fi" is an "A".
  label: {fontVariantLigatures: 'none'},
  caption: {fontVariantLigatures: 'none'},
  mono: {fontVariantLigatures: 'none'},
  mono_bold: {fontVariantLigatures: 'none'},
};

/** What a look's face hands the glyphs it lacks to: some have no arrow or middle dot. */
const SPARE = `, "${house.fonts.label.family}", sans-serif`;

/** The face a role is set in, as the theme names it. */
export const face = (theme: Theme, role: LookFontRole): CSSProperties => {
  const {family, weight, style} = theme.fonts[role] ?? theme.fonts.display;
  return {
    fontFamily: theme.look ? `"${family}"${SPARE}` : family,
    fontWeight: weight,
    ...(style === 'normal' ? {} : {fontStyle: style}),
    ...SHAPING[role],
  };
};

/** What stickers and labels are set in: `TypeSetting.width` measured it in Python. */
export const tag = (theme: Theme): CSSProperties => ({
  ...face(theme, theme.look ? 'label' : 'display'),
  letterSpacing: `${theme.look?.tracking ?? -0.02}em`,
});

const load = ({family, weight, style, file}: FontFace): Promise<unknown> =>
  loadFont({
    family,
    weight: String(weight),
    style,
    url: staticFile(`fonts/${file}`),
    format: 'truetype',
  });

/**
 * The bundled house fonts, staged into the render's public directory by
 * `democut/motion.py`. They are loaded eagerly: the Python side measures text
 * with these exact files, so rendering with a system fallback would silently
 * break the legibility numbers in `render-report.json`.
 *
 * Loaded once, at module scope: `calculateMetadata()` and the render itself
 * run in different browser pages, so a font loaded only in the first would be
 * missing from the second and the layout would silently fall back to a serif.
 */
const loaded: Promise<unknown> = Promise.all(Object.values(house.fonts).map(load));

export const loadMotionFonts = (): Promise<unknown> => loaded;

const dressed = new Map<string, Promise<unknown>>();

/**
 * The faces of a look, which only the props know. Called by every composition
 * while it renders, for the reason above; `loadFont` holds the frame itself.
 */
export const ensureFonts = (theme: Theme): Promise<unknown> => {
  if (!theme.look) {
    return loaded;
  }
  for (const font of Object.values(theme.fonts)) {
    if (!dressed.has(font.file) && !Object.values(house.fonts).some(({file}) => file === font.file)) {
      dressed.set(font.file, load(font));
    }
  }
  return Promise.all([loaded, ...dressed.values()]);
};

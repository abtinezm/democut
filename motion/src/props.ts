/**
 * The contract between the Python engine and this Remotion project.
 *
 * `democut/motion.py` writes exactly this shape to `props.json` and passes it
 * to `remotion render --props=...`. Everything that needs to be *measured* --
 * type sizes, line breaks, window and sticker rectangles, camera keyframes,
 * caption timings, the beat -- is computed in Python, because that side also
 * writes `render-report.json`, which QA checks against the real pixels.
 * This project owns the look: materials, springs, cuts, wobble.
 *
 * Keep this file in sync with `democut/stage.py`.
 */

export type Rect = {
  readonly x: number;
  readonly y: number;
  readonly w: number;
  readonly h: number;
};

/** The four materials of the identity. A tone is a ground and its ink. */
export type Tone = 'ink' | 'paper' | 'volt' | 'tomato';

/** One sampled pose of the media inside its window. `at` is a scene-local frame. */
export type Pose = {
  readonly at: number;
  /** Multiplier on top of the base fit scale, around the window centre. */
  readonly scale: number;
  /** Translation in output pixels, applied after the scale. */
  readonly x: number;
  readonly y: number;
};

export type Word = {
  readonly text: string;
  /** Absolute composition frames. */
  readonly from: number;
  readonly to: number;
};

/** One caption pop: one to three words on one line. */
export type CaptionPop = {
  readonly scene: string;
  readonly from: number;
  readonly durationInFrames: number;
  readonly size: number;
  /**
   * The ground it is drawn over, from each absolute frame on: a pop that
   * straddles a cut changes ink with the picture behind it.
   */
  readonly tones: readonly {readonly at: number; readonly tone: Tone}[];
  readonly words: readonly Word[];
};

/** A word and whether it is the title's one word in the accent serif. */
export type Run = {
  readonly text: string;
  readonly accent: boolean;
  /** The line that slices the C of DemoCut: its middle in the word's own box, the height of the C. */
  readonly cut?: {readonly x: number; readonly y: number; readonly h: number; readonly colour: string; readonly at: number};
};

export type HeadlineBlock = {
  readonly lines: readonly (readonly Run[])[];
  readonly size: number;
  readonly lineHeight: number;
  readonly paddingX: number;
  readonly paddingY: number;
  /** Bounding box of the whole block, in frame pixels. */
  readonly rect: Rect;
  readonly at: number;
  /** Scene-local frame at which it leaves. */
  readonly until: number;
  readonly tone: Tone;
};

export type TerminalRow = {
  readonly text: string;
  readonly kind: 'command' | 'output' | 'result';
  /** Scene-local frame at which this row starts appearing. */
  readonly at: number;
  /** Typed character by character (commands) rather than stamped in. */
  readonly typed: boolean;
  /** A short result is set larger than the transcript around it. */
  readonly size: number;
  readonly top: number;
  readonly height: number;
};

export type Click = {
  readonly at: number;
  /** Media-layer pixels, i.e. already scaled to the window. */
  readonly x: number;
  readonly y: number;
};

/** A punch of the whole card on the beat; `strength` is a share of its size. */
export type Pulse = {
  readonly at: number;
  readonly strength: number;
};

type OverlayCommon = {
  readonly at: number;
  readonly until: number;
  /** The unrotated box, in frame pixels. */
  readonly box: Rect;
  readonly rotate: number;
};

export type StickerOverlay = OverlayCommon & {
  readonly kind: 'sticker';
  readonly lines: readonly string[];
  readonly size: number;
  readonly tone: Tone;
  readonly shape: 'stamp' | 'tape' | 'burst';
};

export type EmojiOverlay = OverlayCommon & {
  readonly kind: 'emoji';
  readonly src: string;
};

export type ImageOverlay = OverlayCommon & {
  readonly kind: 'image';
  /** `insert` takes the whole window for a beat; `photo` is a small print. */
  readonly mode: 'insert' | 'photo' | 'cutout';
  /** A product's own picture: whole and in its own colours, never a halftone. */
  readonly colour: boolean;
  readonly src: string;
  /** Which side of the photo survives the vertical crop. */
  readonly align: 'left' | 'center' | 'right';
  readonly lines: readonly string[];
  readonly size: number;
  readonly tone: Tone;
};

export type LogoOverlay = OverlayCommon & {
  readonly kind: 'logo';
  readonly src: string;
  readonly label: string;
  readonly size: number;
};

export type CounterOverlay = OverlayCommon & {
  readonly kind: 'counter';
  readonly value: number;
  readonly from: number;
  readonly decimals: number;
  readonly prefix: string;
  readonly suffix: string;
  readonly label: string;
  readonly size: number;
  readonly labelSize: number;
};

export type Overlay =
  | StickerOverlay
  | EmojiOverlay
  | ImageOverlay
  | LogoOverlay
  | CounterOverlay;

type SceneCommon = {
  readonly id: string;
  readonly from: number;
  readonly durationInFrames: number;
  /** The first scene is already in motion on frame 0. */
  readonly opening: boolean;
  /** A masked scene lands dead still: QA samples its pixels half a second in. */
  readonly steady: boolean;
  readonly tone: Tone;
  readonly headline: HeadlineBlock | null;
  readonly overlays: readonly Overlay[];
  readonly pulses: readonly Pulse[];
  /** Impact shakes: 2-4 px over 6 frames, never while a mask is sampled. */
  readonly shakes: readonly number[];
  /** Source time shown by the timecode chip at local frame 0, in frames. */
  readonly timecode: number;
  /** Raw footage gets the REC dot. */
  readonly rec: boolean;
  /** Looks only: where the proof shows under an opening headline, inside the window. */
  readonly card?: Rect;
};

/** An opaque privacy fill, in media-layer pixels. */
export type MaskChip = Rect & {
  /** How far the chip overhangs the private area, to round its corners safely. */
  readonly outset: number;
  readonly radius: number;
  readonly label: (Rect & {readonly text: string; readonly size: number}) | null;
};

export type MediaLayer = {
  /** Path relative to the public directory. */
  readonly src: string;
  readonly kind: 'video' | 'image';
  /** Frames of the source to skip (video only). */
  readonly trimBefore: number;
  /** Frames of the source to play before freezing (video only). */
  readonly playDurationInFrames: number;
  /** Size of the media layer in output pixels at pose scale 1. */
  readonly width: number;
  readonly height: number;
  /** Offset of the media layer relative to the window's content box. */
  readonly offsetX: number;
  readonly offsetY: number;
  readonly masks: readonly MaskChip[];
  /** The region the camera looks at, in media-layer pixels. */
  readonly highlight: Rect | null;
  readonly clicks: readonly Click[];
};

export type WindowBox = Rect & {
  readonly radius: number;
};

export type CaptionStrip = {
  readonly lines: readonly string[];
  readonly size: number;
  readonly height: number;
};

export type CaptureScene = SceneCommon & {
  readonly type: 'capture' | 'artifact';
  readonly window: WindowBox;
  readonly media: MediaLayer;
  readonly poses: readonly Pose[];
  readonly strip: CaptionStrip | null;
};

export type TerminalScene = SceneCommon & {
  readonly type: 'terminal';
  readonly window: WindowBox;
  readonly fontSize: number;
  readonly rows: readonly TerminalRow[];
  readonly paddingX: number;
  readonly paddingY: number;
  readonly innerHeight: number;
};

/**
 * Before, the Cut, after: the hook. The raw frame sits small on its own ground,
 * then the house cut opens on the finished framing, full window. `tone` is the
 * ground of the second half.
 */
export type VersusScene = SceneCommon & {
  readonly type: 'versus';
  readonly window: WindowBox;
  readonly before: {
    readonly media: MediaLayer;
    readonly box: Rect;
    readonly rotate: number;
    readonly tone: Tone;
  };
  readonly after: MediaLayer;
  readonly poses: readonly Pose[];
  readonly cutAt: number;
  readonly cutFrames: number;
};

export type SplitPanel = {
  readonly window: WindowBox;
  readonly media: MediaLayer;
};

export type SplitScene = SceneCommon & {
  readonly type: 'split';
  readonly panels: readonly SplitPanel[];
};

export type CommandPill = {
  readonly lines: readonly string[];
  readonly size: number;
  readonly lineHeight: number;
  readonly rect: Rect;
  /** Scene-local frame at which it lands. */
  readonly at: number;
};

/** Looks only: the second half of the end card, the name as large as it goes. */
export type Outro = {
  readonly at: number;
  readonly lines: readonly (readonly Run[])[];
  readonly size: number;
  readonly lineHeight: number;
  readonly rect: Rect;
  readonly link: {readonly text: string; readonly size: number; readonly at: number; readonly rect: Rect} | null;
};

/** A brand's logo, on a plate when it is cut out, or its name when there is no file. */
export type BrandMark = {
  readonly at: number;
  readonly rect: Rect;
  readonly src: string | null;
  readonly plate: string | null;
  readonly pad: number;
  readonly text: string;
  readonly size: number;
};

export type TitleScene = SceneCommon & {
  readonly type: 'title' | 'cta';
  readonly title: {
    readonly lines: readonly (readonly Run[])[];
    readonly size: number;
    readonly lineHeight: number;
    readonly rect: Rect;
  };
  readonly pill: CommandPill | null;
  readonly wordmark: (Rect & {readonly at: number}) | null;
  readonly outro?: Outro | null;
  /** The brand that signs the video in DemoCut's place. */
  readonly mark?: BrandMark | null;
  readonly repo: string;
  /** A photo printed over the whole ground, behind the title. */
  readonly background: {readonly src: string; readonly align: 'left' | 'center' | 'right'} | null;
};

export type Scene = CaptureScene | TerminalScene | VersusScene | SplitScene | TitleScene;

export type HouseTransition = 'cut' | 'zoom-punch' | 'whip-pan';

/** Two per look, in the order of `democut/looks/*.json`. */
export type LookTransition =
  | 'ink-pass'
  | 'sheet'
  | 'hard-cut'
  | 'column-shift'
  | 'pixel-dissolve'
  | 'glitch'
  | 'ball-roll'
  | 'squash'
  | 'panel-rise'
  | 'page-wipe'
  | 'detail-zoom'
  | 'sheet-slide'
  | 'photo-slap'
  | 'tape-rip'
  | 'slab-wipe'
  | 'flash'
  | 'panel-slam'
  | 'focus-flash'
  | 'dissolve'
  | 'letterbox';

export type TransitionKind = HouseTransition | LookTransition;

export type TransitionSpec = {
  readonly after: string;
  readonly kind: TransitionKind;
  readonly durationInFrames: number;
};

export type Printed = {readonly ground: string; readonly ink: string};

/** A ground, its ink, and what stands out on it: `tones_of` in `stage.py`. */
export type ToneColours = Printed & {
  /** Crop marks, bars and frames. */
  readonly mark: string;
  /** A coloured word, or the line under one. */
  readonly word: string;
  /** The block printed behind a word. */
  readonly highlight: Printed;
  /** The line through the C of the logo: at least 3:1 on this ground. */
  readonly cut: string;
};

export type FontRole = 'display' | 'label' | 'accent' | 'mono' | 'mono_bold';

/** Faces only some looks have: `engine.type` in `democut/looks/<slug>.json`. */
export type LookFontRole =
  | FontRole
  | 'caption'
  | 'caption_active'
  | 'text'
  | 'hand'
  | 'cut1'
  | 'cut2'
  | 'serif';

export type LookSlug =
  | 'riso-zine'
  | 'swiss-brutal'
  | 'neon-arcade'
  | 'clay-pop'
  | 'editorial-luxe'
  | 'blueprint'
  | 'scrapbook'
  | 'breaking-news'
  | 'manga'
  | 'cinema-noir';

/** An art direction other than the house one, with every colour and knob it draws from. */
export type LookTheme = {
  readonly slug: LookSlug;
  readonly palette: Readonly<Record<string, string>>;
  readonly knobs: Readonly<Record<string, string | number>>;
  /** Ems, as `TypeSetting` in `stage.py` measured with them. */
  readonly tracking: number;
  readonly wordPadding: number;
  readonly wordGap: number;
  readonly titleGap: number;
  readonly monoAdvance: number;
};

export type FontFace = {
  readonly family: string;
  readonly weight: string | number;
  readonly style: string;
  readonly file: string;
};

export type TypeFace = {readonly role: FontRole; readonly scale: number};

export type CaptionStyle = 'surligne' | 'souligne' | 'couleur';

export type Theme = {
  readonly name: string;
  /** The accent as an area: vivid, with its own ink on it. */
  readonly accentFill: string;
  /** The accent as type, a rule or a thin stroke straight on the base. */
  readonly accentText: string;
  readonly alert: string;
  readonly background: string;
  readonly surface: string;
  readonly border: string;
  readonly text: string;
  readonly muted: string;
  readonly grain: number;
  /** 0..1: how hard punches, shakes and wobbles hit. */
  readonly energy: number;
  readonly terminalBackground: string;
  readonly terminalText: string;
  readonly terminalCommand: string;
  readonly terminalResult: Printed;
  readonly terminalPrompt?: string;
  readonly mask: string;
  readonly maskHatch: string;
  readonly tones: Readonly<Record<Tone, ToneColours>>;
  readonly fonts: Readonly<Record<FontRole, FontFace>> & Readonly<Partial<Record<LookFontRole, FontFace>>>;
  /** What titles and their accent word are set in; `scale` evens out the faces. */
  readonly type: {readonly title: TypeFace; readonly accent: TypeFace};
  /** Absent for the house look. */
  readonly look?: LookTheme;
};

/**
 * The strip every readable element is laid out in. It stops short of the right
 * 12% of the frame, where TikTok draws its action rail, so windows, captions
 * and titles are centred on this column rather than on the frame.
 */
export type Column = {readonly x: number; readonly w: number};

/** The poster frame. `src` is filled once the video it is cut from exists. */
export type CoverProps = {
  readonly tone: Tone;
  readonly src: string | null;
  readonly title: {
    readonly lines: readonly (readonly Run[])[];
    readonly size: number;
    readonly lineHeight: number;
    readonly rect: Rect;
  };
  /** The safe area left under the title, and the proof's card inside it. */
  readonly area: Rect;
  readonly card: Rect;
  /** The number of the episode, over the title. */
  readonly episode?: {readonly text: string; readonly size: number; readonly rect: Rect} | null;
};

export type MotionProps = {
  readonly schema: 2;
  readonly project: string;
  readonly language: string;
  /** The name printed along the film's edge. Empty for none. */
  readonly edge?: string;
  readonly theme: Theme;
  readonly output: {
    readonly width: number;
    readonly height: number;
    readonly fps: number;
    readonly durationInFrames: number;
  };
  readonly hud: {
    readonly y: number;
    readonly size: number;
    readonly height: number;
    readonly disclosure: string;
    readonly disclosureSize: number;
    /** The number in its series, `EP. 2`. Empty for none. */
    readonly episode?: string;
  };
  readonly timeline: {
    readonly y: number;
    readonly h: number;
    /** The narration's own waveform, 0..1. Empty without a voice. */
    readonly wave: readonly number[];
  };
  readonly caption: {readonly top: number; readonly lineHeight: number; readonly style: CaptionStyle};
  readonly column: Column;
  readonly audio: string | null;
  readonly cover: CoverProps | null;
  readonly captions: readonly CaptionPop[];
  readonly scenes: readonly Scene[];
  readonly transitions: readonly TransitionSpec[];
  /**
   * The clock of what runs under the whole film, when its end was drawn with
   * another opening: how many frames later, in a film of how many. The strip
   * then meets the shared end without a jump. See `openings.py`.
   */
  readonly clock?: {readonly shift: number; readonly total: number};
};

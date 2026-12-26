import {Audio} from '@remotion/media';
import {TransitionSeries} from '@remotion/transitions';
import React from 'react';
import {AbsoluteFill, Freeze, staticFile, useCurrentFrame} from 'remotion';
import {Captions} from './components/Captions';
import {Hud} from './components/Hud';
import {Timeline} from './components/Timeline';
import {ensureFonts} from './fonts';
import {kitOf} from './looks';
import {Telling, toldBy} from './looks/kit';
import type {MotionProps, Scene} from './props';
import {CaptureScene} from './scenes/CaptureScene';
import {SplitScene} from './scenes/SplitScene';
import {TerminalScene} from './scenes/TerminalScene';
import {TitleScene} from './scenes/TitleScene';
import {VersusScene} from './scenes/VersusScene';
import {presentationFor, timingFor} from './transitions';

/**
 * The whole video.
 *
 * The scenes live in one `TransitionSeries`, so each transition really overlaps
 * its two neighbours. The captions, the timecode strip and the timeline sit
 * outside it and run on absolute composition frames: they are the bench the
 * cuts happen on.
 */
export const DemoCut: React.FC<MotionProps> = (props) => {
  const kit = kitOf(props.theme);
  void ensureFonts(props.theme);

  return (
    <AbsoluteFill style={{backgroundColor: props.theme.background}}>
      {props.audio ? <Audio src={staticFile(props.audio)} /> : null}
      <TransitionSeries>
        {props.scenes.flatMap((scene, index) => {
          const transition = props.transitions.find((item) => item.after === scene.id);
          const nodes = [
            <TransitionSeries.Sequence
              key={`scene-${scene.id}`}
              name={`${scene.id} (${scene.type})`}
              durationInFrames={scene.durationInFrames}
            >
              <Telling.Provider value={toldBy(props, scene)}>
                <SceneBody
                  scene={scene}
                  props={props}
                  edge={`${props.edge ? `${props.edge}  ` : ''}▸ ${String(index + 1).padStart(2, '0')}   ${String(index + 1).padStart(2, '0')}A`}
                />
              </Telling.Provider>
            </TransitionSeries.Sequence>,
          ];
          if (transition && index < props.scenes.length - 1) {
            nodes.push(
              <TransitionSeries.Transition
                key={`transition-${scene.id}`}
                presentation={presentationFor(transition.kind, props.theme)}
                timing={timingFor(transition.durationInFrames)}
              />,
            );
          }
          return nodes;
        })}
      </TransitionSeries>
      <Clocked film={props} draw={(film) => <Foot {...film} />} />
      <Hud scenes={props.scenes} theme={props.theme} hud={props.hud} column={props.column} />
      <Captions pops={props.captions} theme={props.theme} layout={props.caption} column={props.column} />
      {kit ? null : (
        <Clocked
          film={props}
          draw={({scenes, theme, timeline, column, output}) => (
            <Timeline scenes={scenes} theme={theme} strip={timeline} column={column} total={output.durationInFrames} />
          )}
        />
      )}
    </AbsoluteFill>
  );
};

/** What counts the whole film, on the clock of the film its end was drawn in. */
const Clocked: React.FC<{
  readonly film: MotionProps;
  readonly draw: (film: MotionProps) => React.ReactNode;
}> = ({film, draw}) => {
  const frame = useCurrentFrame();
  const {clock} = film;
  if (!clock) {
    return draw(film);
  }
  return (
    <Freeze frame={Math.max(0, frame + clock.shift)}>
      {draw({
        ...film,
        output: {...film.output, durationInFrames: clock.total},
        scenes: film.scenes.map((scene, index) =>
          index ? {...scene, from: scene.from + clock.shift} : {...scene, durationInFrames: scene.durationInFrames + clock.shift},
        ),
      })}
    </Freeze>
  );
};

/** The look's strip under the captions: one drawing for the film, told by the scene on air. */
const Foot: React.FC<MotionProps> = (props) => {
  const frame = useCurrentFrame();
  const kit = kitOf(props.theme);
  let end = 0;
  const live =
    props.scenes.find((scene) => {
      const over = props.transitions.find((item) => item.after === scene.id)?.durationInFrames ?? 0;
      end += scene.durationInFrames - over;
      return frame < end;
    }) ?? props.scenes[props.scenes.length - 1];

  return kit?.Footer ? (
    <Telling.Provider value={toldBy(props, live)}>
      <kit.Footer theme={props.theme} film={props} />
    </Telling.Provider>
  ) : null;
};

const SceneBody: React.FC<{
  readonly scene: Scene;
  readonly props: MotionProps;
  readonly edge: string;
}> = ({scene, props, edge}) => {
  const {theme, column} = props;
  switch (scene.type) {
    case 'capture':
    case 'artifact':
      return <CaptureScene scene={scene} theme={theme} edge={edge} />;
    case 'terminal':
      return <TerminalScene scene={scene} theme={theme} edge={edge} />;
    case 'versus':
      return <VersusScene scene={scene} theme={theme} edge={edge} />;
    case 'split':
      return <SplitScene scene={scene} theme={theme} edge={edge} />;
    case 'title':
    case 'cta':
      return <TitleScene scene={scene} theme={theme} column={column} edge={edge} />;
    default:
      return null;
  }
};

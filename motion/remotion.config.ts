import {Config} from '@remotion/cli/config';

/**
 * Defaults for `npx remotion render`/`still`. The Python engine passes the
 * encoding flags it needs explicitly, so these only cover what is the same in
 * every DemoCut render.
 */
Config.setVideoImageFormat('jpeg');
Config.setStillImageFormat('png');
Config.setPixelFormat('yuv420p');
Config.setCodec('h264');
Config.setChromiumOpenGlRenderer('angle');
Config.setConcurrency(null);

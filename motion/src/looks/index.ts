import type {LookSlug, Theme} from '../props';
import {blueprint} from './blueprint';
import {breakingNews} from './breaking-news';
import {cinemaNoir} from './cinema-noir';
import {clayPop} from './clay-pop';
import {editorialLuxe} from './editorial-luxe';
import type {LookKit} from './kit';
import {manga} from './manga';
import {neonArcade} from './neon-arcade';
import {risoZine} from './riso-zine';
import {scrapbook} from './scrapbook';
import {swissBrutal} from './swiss-brutal';

/** The house look has no kit: the components themselves are its look. */
const KITS: Readonly<Record<LookSlug, LookKit>> = {
  'riso-zine': risoZine,
  'swiss-brutal': swissBrutal,
  'neon-arcade': neonArcade,
  'clay-pop': clayPop,
  'editorial-luxe': editorialLuxe,
  blueprint,
  scrapbook,
  'breaking-news': breakingNews,
  manga,
  'cinema-noir': cinemaNoir,
};

export const kitOf = (theme: Theme): LookKit | null => (theme.look ? KITS[theme.look.slug] : null);

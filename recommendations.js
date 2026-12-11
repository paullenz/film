// Content-based recommendations. All personal signals come from the visitor's saved list.
const genreAliases = {
  'Action & Adventure': ['Action', 'Adventure'],
  'Mystery & Thriller': ['Mystery', 'Thriller'],
  'Science-Fiction': ['Science Fiction'],
  'Kids & Family': ['Family'],
  'Music & Musical': ['Music'],
  'War & Military': ['War'],
  'Made in Europe': []
};
const normalise = value => value.normalize('NFKD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
const clamp = value => Math.max(0, Math.min(1, value));

export function createRecommender(films, credits, ratings) {
  const features = new Map();
  const genreCounts = new Map();
  for (const film of films) {
    const credit = credits[film[6]] || {};
    const genres = [...new Set(film[4].flatMap(genre => genreAliases[genre] || [genre]))];
    const feature = {
      film, genres,
      directors: (credit.directors || []).map(normalise),
      cast: (credit.cast || []).map(normalise),
      language: film[5],
      year: film[1]
    };
    features.set(film[6], feature);
    for (const genre of genres) genreCounts.set(genre, (genreCounts.get(genre) || 0) + 1);
  }
  const genreWeight = genre => Math.sqrt(1 + Math.log((films.length + 1) / ((genreCounts.get(genre) || 0) + 1)));
  let cachedSignature = '';
  let cachedProfile;

  function profileFor(marks) {
    const seeds = films.filter(film => marks[film[6]]?.highly_rated).map(film => features.get(film[6]));
    const signature = seeds.map(seed => seed.film[6]).join('\n');
    if (cachedProfile && signature === cachedSignature) return cachedProfile;
    const profile = {seeds, genres: new Map(), directors: new Map(), cast: new Map(), languages: new Map(), decades: new Map()};
    const add = (map, key, weight = 1) => map.set(key, (map.get(key) || 0) + weight);
    for (const seed of seeds) {
      const genreNorm = Math.sqrt(seed.genres.reduce((sum, genre) => sum + genreWeight(genre) ** 2, 0)) || 1;
      for (const genre of seed.genres) add(profile.genres, genre, genreWeight(genre) / genreNorm);
      for (const director of seed.directors) add(profile.directors, director);
      for (const actor of seed.cast) add(profile.cast, actor);
      if (seed.language) add(profile.languages, seed.language);
      if (Number.isFinite(seed.year)) add(profile.decades, Math.floor(seed.year / 10) * 10);
    }
    profile.genreNorm = Math.sqrt([...profile.genres.values()].reduce((sum, value) => sum + value ** 2, 0)) || 1;
    profile.scores = new Map();
    cachedSignature = signature;
    cachedProfile = profile;
    return profile;
  }

  function quality(film) {
    const rating = ratings[film[6]];
    const votes = Math.max(0, rating?.votes || 0);
    const audience = votes ? (rating.rating * votes + 6.5 * 100) / (votes + 100) : 6.5;
    const critics = film[2] === null ? 0.5 : film[2] / 100;
    return 0.55 * clamp((audience - 5) / 3.5) + 0.45 * critics;
  }

  function score(feature, profile) {
    const cached = profile.scores.get(feature.film[6]);
    if (cached !== undefined) return cached;
    const genreNorm = Math.sqrt(feature.genres.reduce((sum, genre) => sum + genreWeight(genre) ** 2, 0)) || 1;
    const genreMatch = feature.genres.reduce((sum, genre) => sum + genreWeight(genre) * (profile.genres.get(genre) || 0), 0) / (genreNorm * profile.genreNorm);
    const directorCount = Math.max(0, ...feature.directors.map(name => profile.directors.get(name) || 0));
    const castCount = feature.cast.reduce((sum, name) => sum + (profile.cast.get(name) || 0), 0);
    if (!genreMatch && !directorCount && !castCount) return 0;
    const size = Math.sqrt(profile.seeds.length);
    const era = [...profile.decades].reduce((sum, [decade, count]) => sum + count * Math.exp(-Math.abs(feature.year - decade - 5) / 25), 0) / profile.seeds.length;
    const language = (profile.languages.get(feature.language) || 0) / profile.seeds.length;
    const value = 0.62 * genreMatch + 0.62 * Math.min(1, directorCount / size) +
      0.18 * Math.min(1, castCount / size) + 0.05 * era + 0.025 * language + 0.30 * quality(feature.film);
    profile.scores.set(feature.film[6], value);
    return value;
  }

  function reasonFor(feature, seeds) {
    let best;
    for (const seed of seeds) {
      const directors = feature.directors.filter(name => seed.directors.includes(name));
      const actors = feature.cast.filter(name => seed.cast.includes(name));
      const genres = feature.genres.filter(genre => seed.genres.includes(genre));
      const overlap = genres.length / Math.max(1, new Set([...feature.genres, ...seed.genres]).size);
      const strength = 3 * directors.length + 0.6 * actors.length + overlap;
      if (!best || strength > best.strength) best = {seed, directors, actors, genres, strength};
    }
    if (!best) return '';
    const title = best.seed.film[0] + ' (' + best.seed.film[1] + ')';
    const credit = credits[feature.film[6]] || {};
    if (best.directors.length) {
      const name = credit.directors.find(name => normalise(name) === best.directors[0]);
      return 'Directed by ' + name + ', whose ' + title + ' you highly rated.';
    }
    if (best.actors.length) {
      const name = credit.cast.find(name => normalise(name) === best.actors[0]);
      return 'Features ' + name + ', who also appears in ' + title + ', which you highly rated.';
    }
    const genres = best.genres.slice(0, 2).join(' and ');
    return 'Shares ' + genres + ' with ' + title + ', which you highly rated.';
  }

  function similarity(a, b) {
    const overlap = a.genres.filter(genre => b.genres.includes(genre)).length / Math.max(1, new Set([...a.genres, ...b.genres]).size);
    const director = a.directors.some(name => b.directors.includes(name));
    return 0.06 * overlap + (director ? 0.14 : 0);
  }

  return {
    recommend(candidates, marks, excluded = new Set(), count = 12) {
      const profile = profileFor(marks);
      if (!profile.seeds.length) return {items: [], seedCount: 0};
      const ranked = candidates.filter(film => !marks[film[6]]?.seen && !marks[film[6]]?.highly_rated)
        .map(film => ({feature: features.get(film[6]), score: score(features.get(film[6]), profile)}))
        .filter(item => item.score > 0)
        .sort((a, b) => b.score - a.score || a.feature.film[0].localeCompare(b.feature.film[0]));
      // Cycle through the strongest 120 matches, keeping later batches relevant.
      const pool = ranked.slice(0, 120).filter(item => !excluded.has(item.feature.film[6]));
      const selected = [];
      const titles = new Set();
      while (pool.length && selected.length < count) {
        let bestIndex = 0;
        let bestValue = -Infinity;
        for (let index = 0; index < pool.length; index++) {
          const item = pool[index];
          const penalty = Math.max(0, ...selected.map(other => similarity(item.feature, other.feature)));
          const value = item.score - penalty;
          if (value > bestValue) { bestIndex = index; bestValue = value; }
        }
        const [item] = pool.splice(bestIndex, 1);
        const title = normalise(item.feature.film[0]);
        if (titles.has(title)) continue;
        titles.add(title);
        selected.push(item);
      }
      return {
        seedCount: profile.seeds.length,
        items: selected.map(item => ({film: item.feature.film, reason: reasonFor(item.feature, profile.seeds)}))
      };
    }
  };
}

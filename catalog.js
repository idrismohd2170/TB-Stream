// Turns release names into movie and series cards, and picks the right artwork for each.
"use strict";
(function (root) {
  // The first of these ends the title: "Heat 1995 1080p BluRay" is "Heat".
  const TAGS = /\b(2160p|1080[pi]|720p|576p|480p|4k|uhd|blu ?ray|b[dr]rip|web ?dl|web ?rip|web|hdtv|dvd ?rip|hdrip|remux|x26[45]|h ?26[45]|hevc|avc|10bit|proper|repack|extended|unrated|imax|complete|multi|dual audio)\b/i;
  const EPISODE = /\bs(\d{1,2}) ?e(\d{1,3})|\b(\d{1,2})x(\d{2,3})\b/i;
  const SEASON = /\b(?:season|series) ?(\d{1,2})\b|\bs(\d{1,2})\b/i;

  function parseName(raw) {
    let text = String(raw).split("/").pop()
      .replace(/\.(mkv|mp4|m4v|avi|mov|webm|ts|m2ts|wmv|flv|mpe?g|iso)$/i, "")
      .replace(/^\s*(\[[^\]]*\]\s*)+/, "")
      .replace(/^\s*www\.\S+\s*-\s*/i, "")
      .replace(/[._]+/g, " ").replace(/[()\[\]{}]/g, " ").replace(/\s+/g, " ").trim();
    let season = null, episode = null, end = text.length;
    const cut = match => { if (match) end = Math.min(end, match.index); };

    let m = EPISODE.exec(text);
    if (m) { season = Number(m[1] ?? m[3]); episode = Number(m[2] ?? m[4]); cut(m); }
    else if ((m = SEASON.exec(text))) { season = Number(m[1] ?? m[2]); cut(m); }
    else if ((m = / - (\d{1,3})(?:v\d)?(?= |$)/.exec(text))) { season = 1; episode = Number(m[1]); cut(m); }
    cut(TAGS.exec(text));

    // The last year wins, and a year at the very start is a title ("1917 2019", "2012").
    const years = [...text.slice(0, end).matchAll(/\b(19|20)\d\d\b/g)].filter(y => y.index > 0);
    const year = years.length ? Number(years[years.length - 1][0]) : null;
    if (year) end = years[years.length - 1].index;

    return {title: text.slice(0, end).replace(/[\s\-–:]+$/, "").trim(), year, season, episode};
  }

  const norm = title => String(title).normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .toLowerCase().replace(/&/g, "and").replace(/^the\s+/, "").replace(/[^\p{L}\p{N}]+/gu, "");

  function describe(item, file) {
    const own = parseName(file.name), pack = parseName(item.name);
    const isSeries = own.episode !== null || own.season !== null || pack.season !== null || pack.episode !== null;
    if (isSeries) {
      // Names like "01.mkv" or "E05 - Title.mkv" carry only the episode number.
      const bare = /^(?:e|ep|episode)? ?(\d{1,3})\b/i.exec(file.name.replace(/[._]+/g, " "));
      const named = own.episode !== null && own.title;
      return {type: "series",
        title: (named ? own.title : pack.title) || own.title || item.name,
        year: named ? own.year || pack.year : pack.year,
        season: own.season ?? pack.season ?? 1,
        episode: own.episode ?? (bare ? Number(bare[1]) : pack.episode)};
    }
    // A movie collection names each film in its files; anything else belongs to the download.
    const source = own.year && own.title ? own : pack.title ? pack : own;
    return {type: "movie", title: source.title || item.name, year: source.year, season: null, episode: null};
  }

  function buildCatalog(items) {
    const cards = new Map();
    for (const item of items) for (const file of item.files) {
      const d = describe(item, file);
      const key = `${d.type}:${norm(d.title) || d.title}:${d.year || ""}`;
      if (!cards.has(key))
        cards.set(key, {key, type: d.type, title: d.title, year: d.year, added: "", entries: []});
      const card = cards.get(key);
      card.added = item.added > card.added ? item.added : card.added;
      card.entries.push({item, file, season: d.season, episode: d.episode});
    }
    // Releases often leave the year out of a series name: fold those into the dated card.
    for (const [key, card] of [...cards]) {
      if (card.type !== "series" || card.year) continue;
      const dated = [...cards.values()].filter(c => c !== card && c.key.startsWith(key));
      if (dated.length !== 1) continue;
      dated[0].entries.push(...card.entries);
      if (card.added > dated[0].added) dated[0].added = card.added;
      cards.delete(key);
    }
    for (const card of cards.values()) card.entries.sort((a, b) =>
      (a.season - b.season) || (a.episode - b.episode) || (b.file.size - a.file.size));
    return [...cards.values()].sort((a, b) => b.added.localeCompare(a.added));
  }

  // Only an exact title counts: a wrong poster is worse than none.
  function bestMatch(card, metas) {
    return (metas || []).find(meta => {
      const year = parseInt(meta.releaseInfo || meta.year, 10);
      return norm(meta.name) === norm(card.title) &&
        (!card.year || !year || Math.abs(year - card.year) <= 1);
    }) || null;
  }

  const catalog = {parseName, buildCatalog, bestMatch, norm};
  if (typeof module !== "undefined") module.exports = catalog;
  else root.catalog = catalog;
})(typeof window === "undefined" ? null : window);

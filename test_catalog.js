// Run with: node --test test_catalog.js
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const {parseName, buildCatalog, bestMatch, watchState} = require("./catalog.js");

const item = (id, name, files, added = "") => ({kind: "t", id, name, added,
  files: files.map((f, i) => ({id: i, name: f, size: 1, subs: []}))});

test("release names", () => {
  const p = (name, title, year, season, episode) =>
    assert.deepStrictEqual(parseName(name), {title, year, season, episode}, name);
  p("Heat.1995.1080p.BluRay.x264-GRP.mkv", "Heat", 1995, null, null);
  p("1917 (2019) [2160p]", "1917", 2019, null, null);
  p("2012.1080p.mkv", "2012", null, null, null);
  p("Blade.Runner.2049.2017.2160p", "Blade Runner 2049", 2017, null, null);
  p("Breaking.Bad.S01E02.720p.mkv", "Breaking Bad", null, 1, 2);
  p("The Wire Season 3 Complete", "The Wire", null, 3, null);
  p("[SubsGroup] Frieren - 05 (1080p).mkv", "Frieren", null, 1, 5);
  p("www.Site.org - Dune.Part.Two.2024.WEB-DL.mkv", "Dune Part Two", 2024, null, null);
});

test("episodes from several downloads make one series card", () => {
  const cards = buildCatalog([
    item(1, "Show.2020.S02.1080p", ["Show.S02E01.mkv", "02 - Two.mkv"], "2026-01-02"),
    item(2, "Show S01E01 720p", ["Show.S01E01.720p.mkv"], "2026-01-03"),
    item(3, "Heat.1995.1080p", ["Heat.1995.1080p.mkv", "Behind the scenes.mkv"], "2026-01-01"),
  ]);
  assert.deepStrictEqual(cards.map(c => [c.type, c.title, c.entries.length]),
    [["series", "Show", 3], ["movie", "Heat", 2]]);
  assert.deepStrictEqual(cards[0].entries.map(e => [e.season, e.episode]), [[1, 1], [2, 1], [2, 2]]);
});

test("artwork needs the same title and a close year", () => {
  const metas = [{name: "Heat Wave", releaseInfo: "1995"}, {name: "Heat", releaseInfo: "1986"},
    {name: "Heat", releaseInfo: "1995", id: "right"}];
  assert.strictEqual(bestMatch({title: "heat", year: 1995}, metas).id, "right");
  assert.strictEqual(bestMatch({title: "Heat", year: 2020}, metas), null);
  assert.strictEqual(bestMatch({title: "The Office", year: null}, [{name: "Office", releaseInfo: "2005–2013"}]) !== null, true);
});

test("words and numbers that belong to the title", () => {
  const title = name => parseName(name).title;
  assert.strictEqual(title("A.Complete.Unknown.2024.1080p.mkv"), "A Complete Unknown");
  assert.strictEqual(title("Madame.Web.2024.1080p.mkv"), "Madame Web");
  assert.strictEqual(title("Show.Extended.1080p.mkv"), "Show");
  assert.strictEqual(title("Movie.2020.WEB.x264.mkv"), "Movie");
  assert.strictEqual(parseName("Kill Bill - 2 (2004).mkv").episode, null);
  const card = {title: "Wonder Woman", year: 1984};
  assert.ok(bestMatch(card, [{name: "Wonder Woman 1984", releaseInfo: "2020"}]));
});

test("next episode and continue watching", () => {
  const [card] = buildCatalog([{kind: "t", id: 1, name: "Show.S01", added: "", files:
    ["E01.2160p", "E01.1080p", "E02", "E03", "E04"].map((n, i) =>
      ({id: i, name: `Show.S01${n}.mkv`, size: 10 - i, subs: []}))}]);
  const state = progress => {
    const s = watchState(card, progress);
    return [s.next.file.id, s.watching, s.done];
  };
  const seen = updated => ({position: 0, watched: true, updated});
  assert.deepStrictEqual(state({}), [0, false, false]);
  assert.deepStrictEqual(state({"t-1-0": seen(1)}), [2, true, false]);  // not the 1080p copy of E01
  assert.deepStrictEqual(state({"t-1-3": seen(1)}), [4, true, false]);  // carries on after E03
  assert.deepStrictEqual(state({"t-1-2": {position: 50, updated: 2}, "t-1-3": seen(1)}), [2, true, false]);
  assert.deepStrictEqual(state({"t-1-1": seen(1), "t-1-2": seen(2), "t-1-3": seen(3), "t-1-4": seen(4)}),
    [0, false, true]);
});

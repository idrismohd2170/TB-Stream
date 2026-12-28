// Run with: node --test test_catalog.js
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const {parseName, buildCatalog, bestMatch} = require("./catalog.js");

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

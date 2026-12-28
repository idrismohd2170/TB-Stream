// Run with: node --test android/test.js
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const {createApp, buildItem, matchSubs} = require("./android.js");

const video = (id, name, extra) => ({id, name: `Show/${name}`, short_name: name, size: 1e9, ...extra});

function setup() {
  const data = new Map(), plays = [], state = {time: 1e12, result: "", key: ""};
  const show = {id: 7, name: "Show", download_present: true, files: [video(2, "Show.S01E10.mkv"),
    video(1, "Show.S01E02.mkv"), video(3, "Show.S01E02.en.srt"), video(4, "sample.mkv", {size: 10})]};
  let app;
  const Android = {
    hasKey: () => !!state.key, setKey: k => { state.key = k; }, playerInstalled: () => true,
    takeResult: () => { const r = state.result; state.result = ""; return r; },
    play: (url, title, position, subs) => { plays.push({url, title, position, subs: JSON.parse(subs)}); return ""; },
    request(id, path, key) {
      let status = 200, body = {success: true, data: []};
      if (key === "wrong") { status = 403; body = {success: false, detail: "Bad token"}; }
      else if (path.startsWith("torrents/mylist")) body.data = [show];
      else if (path.startsWith("usenet/mylist")) { status = 403; body = {success: false, detail: "No usenet"}; }
      else if (path.includes("requestdl")) body.data = "https://cdn/" + path.match(/file_id=(\d+)/)[1];
      setImmediate(() => app.reply(id, status, JSON.stringify(body)));
    },
  };
  const storage = {getItem: k => data.get(k) ?? null, setItem: (k, v) => data.set(k, v)};
  app = createApp(Android, storage, () => state.time);
  const progress = async () => (await app.api("/api/progress")).progress;
  const finish = async (seconds, result) => {
    state.time += seconds * 1000;
    state.result = JSON.stringify({ok: true, position: -1, duration: -1, ...result});
    await app.collect();
  };
  const start = () => app.api("/api/play", {kind: "t", id: 7, file_id: 1});
  return {app, state, plays, progress, finish, start};
}

test("library rules match the desktop app", () => {
  const item = buildItem("t", {id: 1, download_present: true, files: [video(2, "S.E10.mkv"),
    video(1, "S.E2.mkv"), video(3, "sample.mkv", {size: 1})]});
  assert.deepStrictEqual(item.files.map(f => f.id), [1, 2]);
  assert.strictEqual(buildItem("t", {id: 1, cached: true, files: [video(1, "a.mkv")]}), null);
  const files = [video(1, "a.mkv")];
  assert.strictEqual(buildItem("t", {id: 1, download_present: false, download_finished: true, files}), null);
  assert.ok(buildItem("t", {id: 1, download_finished: true, files}));
  const f = name => ({name: `Pack/${name}`, short_name: name.split("/").pop()});
  const subs = [f("S01.E02.eng.srt"), f("1x03.srt"), f("11.srt"), f("Subs/1/English.srt")];
  const names = v => matchSubs(f(v), subs, 3).map(s => s.name.slice(5));
  assert.deepStrictEqual(names("Show.S01E02.mkv"), ["S01.E02.eng.srt"]);
  assert.deepStrictEqual(names("Show.S01E03.mkv"), ["1x03.srt"]);
  assert.deepStrictEqual(names("1.mkv"), ["Subs/1/English.srt"]);
});

test("a wrong key is not saved, a failing source is reported", async () => {
  const {app, state} = setup();
  await assert.rejects(app.api("/api/key", {api_key: "wrong"}), /Bad token/);
  assert.strictEqual(state.key, "");
  await app.api("/api/key", {api_key: " good "});
  assert.strictEqual(state.key, "good");
  await app.api("/api/library");
  assert.deepStrictEqual((await app.api("/api/library")).errors, ["usenet: No usenet"]);
});

test("leaving part way saves the position and resumes there", async () => {
  const {plays, progress, finish, start} = setup();
  await start();
  assert.deepStrictEqual(plays[0], {url: "https://cdn/1", title: "Show.S01E02.mkv", position: 1,
    subs: ["https://cdn/3"]});
  await finish(100, {position: 600000, duration: 2400000});
  assert.strictEqual((await progress())["t-7-1"].position, 600);
  await start();
  assert.strictEqual(plays[1].position, 600000);
});

test("reaching the end marks watched and plays the next episode", async () => {
  const {plays, progress, finish, start} = setup();
  await start();
  await finish(2400);
  assert.strictEqual((await progress())["t-7-1"].watched, true);
  assert.strictEqual(plays[1].url, "https://cdn/2");
});

test("a stream that dies early keeps the position and starts nothing", async () => {
  const {app, plays, progress, finish, start} = setup();
  await start();
  await finish(5);
  assert.match((await app.api("/api/progress")).error, /stopped right away/);
  await start();
  await finish(120);  // unknown length: two minutes is not enough
  assert.deepStrictEqual(await progress(), {});
  await start();
  await finish(100, {position: 600000, duration: 2400000});
  await start();
  await finish(60);  // 600 + 60 s of 2400 s: not the end
  assert.strictEqual((await progress())["t-7-1"].position, 600);
  assert.strictEqual(plays.length, 4);
});

test("a second tap does not start a second launch", async () => {
  const {plays, state, start} = setup();
  await Promise.all([start(), start()]);
  await start();
  assert.strictEqual(plays.length, 1);
  state.time += 3000;
  await start();
  assert.strictEqual(plays.length, 2);
});

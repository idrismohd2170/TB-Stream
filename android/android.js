// Android replacement for tbstream.py: answers the same /api/... calls inside the WebView.
// The library rules mirror tbstream.py. Change both together.
"use strict";
(function (root) {
  const KINDS = {t: ["torrents", "torrent_id"], u: ["usenet", "usenet_id"], w: ["webdl", "web_id"]};
  const VIDEO = /\.(mkv|mp4|m4v|avi|mov|webm|ts|m2ts|wmv|flv|mpe?g|ogv|3gp|vob|iso)$/i;
  const SUB = /\.(srt|ass|ssa|vtt|sub)$/i;
  const EPISODE = /s(\d{1,2})[ ._-]?e(\d{1,3})|(?<![a-z\d])(\d{1,2})x(\d{2,3})(?![a-z\d])/gi;

  const fileName = f => f.short_name || String(f.name || "").split("/").pop();
  const isVideo = f => !SUB.test(fileName(f)) &&
    (VIDEO.test(fileName(f)) || String(f.mimetype || "").startsWith("video/"));
  const isSample = f => /sample/i.test(fileName(f)) && (f.size || 0) < 300 * 1024 * 1024;

  function episodeOf(text) {
    const last = [...text.matchAll(EPISODE)].pop();
    return last ? last.slice(1).filter(g => g !== undefined).map(Number).join("x") : null;
  }

  function matchSubs(video, subs, videoCount) {
    if (videoCount === 1) return subs;
    const stem = fileName(video).replace(/\.[^.]*$/, "").toLowerCase();
    const episode = episodeOf(stem);
    return subs.filter(sub => {
      const full = String(sub.name || fileName(sub)).toLowerCase();
      const named = full.split("/").some(part =>
        part === stem || [".", "_", "-"].some(c => part.startsWith(stem + c)));
      return named || (episode !== null && episodeOf(full) === episode);
    });
  }

  function buildItem(kind, raw) {
    // "present" means the files are still on TorBox; "finished" stays true after they are gone.
    if (!(raw.download_present ?? raw.download_finished)) return null;
    const files = raw.files || [];
    let videos = files.filter(isVideo);
    const real = videos.filter(f => !isSample(f));
    if (real.length) videos = real;
    if (!videos.length) return null;
    const path = f => String(f.name || fileName(f));
    videos.sort((a, b) => path(a).localeCompare(path(b), undefined, {numeric: true, sensitivity: "base"}));
    const subs = files.filter(f => SUB.test(fileName(f)));
    return {
      kind, id: raw.id, name: raw.name || fileName(videos[0]), added: raw.created_at || "",
      files: videos.map(f => ({id: f.id, name: fileName(f), size: f.size || 0,
        subs: matchSubs(f, subs, videos.length).map(s => ({id: s.id, name: fileName(s)}))})),
    };
  }

  // Android = the Java bridge, storage = localStorage, now = clock in milliseconds.
  function createApp(Android, storage, now) {
    let items = null, errors = [], lastError = "", nextId = 0, starting = false, launched = -Infinity;
    const waiting = new Map();

    const read = (name, fallback) => {
      try { return JSON.parse(storage.getItem(name)) ?? fallback; } catch (e) { return fallback; }
    };
    const write = (name, value) => storage.setItem(name, JSON.stringify(value));

    function reply(id, status, text) {
      const done = waiting.get(id);
      if (!done) return;
      waiting.delete(id);
      let body = null;
      try { body = JSON.parse(text); } catch (e) { /* handled below */ }
      if (status === 0) done.reject(new Error("Cannot reach TorBox: " + text));
      else if (status >= 400 || !body || !body.success)
        done.reject(new Error(body?.detail || body?.error || `TorBox answered HTTP ${status}`));
      else done.resolve(body.data);
    }

    // key "" means the saved key. Java adds ?token= for requestdl.
    function get(path, key = "") {
      return new Promise((resolve, reject) => {
        const id = ++nextId;
        waiting.set(id, {resolve, reject});
        Android.request(id, path, key);
      });
    }

    async function mylist(kind, fresh) {
      let all = [], offset = 0;
      for (;;) {
        const page = await get(`${KINDS[kind][0]}/mylist?offset=${offset}&limit=1000` +
          (fresh ? "&bypass_cache=true" : "")) || [];
        all = all.concat(page);
        if (page.length < 1000) return all;
        offset += 1000;
      }
    }

    async function library(fresh) {
      if (items && !fresh) return {items, errors};
      const found = [], failed = [];
      await Promise.all(Object.keys(KINDS).map(async kind => {
        try { found.push(...(await mylist(kind, fresh)).map(raw => buildItem(kind, raw)).filter(Boolean)); }
        catch (e) { failed.push(`${KINDS[kind][0]}: ${e.message}`); }
      }));
      if (failed.length && !found.length) throw new Error(failed.join("; "));
      found.sort((a, b) => b.added.localeCompare(a.added));
      items = found; errors = failed;
      return {items, errors};
    }

    const link = (kind, itemId, fileId) =>
      get(`${KINDS[kind][0]}/requestdl?${KINDS[kind][1]}=${itemId}&file_id=${fileId}`);

    // A second tap would make Android cancel one launch and lose the record of the other.
    async function play(kind, itemId, fileId, fromStart) {
      if (starting || now() - launched < 2000) return;
      starting = true;
      try { await launch(kind, itemId, fileId, fromStart); }
      finally { starting = false; }
    }

    async function launch(kind, itemId, fileId, fromStart) {
      lastError = "";
      const item = (await library()).items.find(i => i.kind === kind && i.id === itemId);
      const file = item?.files.find(f => f.id === fileId);
      if (!file) throw new Error("That file is no longer in the library. Press Refresh.");
      const url = await link(kind, itemId, fileId);
      const subs = [];
      for (const sub of file.subs) {
        try { subs.push(await link(kind, itemId, sub.id)); }
        catch (e) { /* a missing subtitle must not block the video */ }
      }
      const key = `${kind}-${itemId}-${fileId}`;
      const saved = read("tb.progress", {})[key] || {};
      const position = fromStart ? 0 : saved.position || 0;
      write("tb.playing", {key, kind, itemId, fileId, position, started: now()});
      // At least 1 ms, so mpv-android does not fall back to its own remembered position.
      const problem = Android.play(url, file.name, Math.max(1, Math.round(position * 1000)),
        JSON.stringify(subs));
      if (problem) throw new Error(problem);
      launched = now();
    }

    function save(key, position, duration, watched) {
      const all = read("tb.progress", {});
      all[key] = {position, duration, watched: watched || all[key]?.watched || false,
        updated: Math.floor(now() / 1000)};
      write("tb.progress", all);
    }

    // Called when mpv-android hands control back.
    async function collect() {
      const text = Android.takeResult();
      const playing = read("tb.playing", null);
      if (!text || !playing) return;
      write("tb.playing", null);
      launched = -Infinity;
      const result = JSON.parse(text);
      if (!result.ok) { lastError = "mpv closed without saying where you stopped."; return; }
      if (result.position >= 0) {  // the user left part way
        const position = result.position / 1000, duration = result.duration / 1000;
        if (position < 10 || !(duration > 0)) return;
        const watched = position / duration >= 0.9;
        save(playing.key, watched ? 0 : position, duration, watched);
        return;
      }
      // No position means mpv reached the end of the stream. A dead link looks the same
      // (mpv-android still answers OK), so judge by the time spent.
      const elapsed = (now() - playing.started) / 1000;
      const duration = read("tb.progress", {})[playing.key]?.duration || 0;
      if (elapsed < 30) { lastError = "mpv stopped right away. The link may have failed."; return; }
      // With no known length yet, ask for five minutes before calling it watched.
      if (duration ? playing.position + elapsed < duration * 0.5 : elapsed < 300) return;
      save(playing.key, 0, duration, true);
      const item = (await library()).items.find(i => i.kind === playing.kind && i.id === playing.itemId);
      const index = item ? item.files.findIndex(f => f.id === playing.fileId) : -1;
      const next = index >= 0 && item.files[index + 1];
      if (next) {
        try { await play(playing.kind, playing.itemId, next.id, false); }
        catch (e) { lastError = e.message; }
      }
    }

    async function api(path, body) {
      const [route, query] = path.split("?");
      if (route === "/api/status") return {has_key: Android.hasKey(), mpv: Android.playerInstalled()};
      if (route === "/api/library") return library(query === "refresh=1");
      if (route === "/api/progress") return {progress: read("tb.progress", {}), error: lastError};
      if (route === "/api/key") {
        const key = body.api_key.trim();
        await get("user/me", key);  // reject a wrong key before saving it
        Android.setKey(key);
        items = null;
      } else if (route === "/api/play") {
        await play(body.kind, body.id, body.file_id, body.from_start);
      } else if (route === "/api/watched") {
        const all = read("tb.progress", {});
        if (body.watched) all[body.key] = {position: 0, duration: all[body.key]?.duration || 0,
          watched: true, updated: Math.floor(now() / 1000)};
        else delete all[body.key];
        write("tb.progress", all);
      } else throw new Error("not found");
      return {ok: true};
    }

    return {api, reply, collect, buildItem, matchSubs};
  }

  if (typeof module !== "undefined") { module.exports = {createApp, buildItem, matchSubs}; return; }
  const app = createApp(root.Android, root.localStorage, () => Date.now());
  root.localApi = app.api;
  root.tbReply = app.reply;
  root.tbResume = () => app.collect().catch(e => console.error(e))
    .then(() => root.onPlayerReturn && root.onPlayerReturn());
  // A result can arrive before the page exists, if Android closed the app while mpv was open.
  root.addEventListener("load", root.tbResume);
})(typeof window === "undefined" ? null : window);

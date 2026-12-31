/* Behavioural test for the background preload in stream-player.js.
   Runs the real script against a stubbed DOM, a fake <video>, an in-memory
   origin-private file system and a scripted fetch(). No browser needed. */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");

const SCRIPT = fs.readFileSync(path.join(__dirname, "..", "..", "filed", "assets", "stream-player.js"), "utf8");

function makeEl(tag) {
    const el = {
        tagName: String(tag || "div").toUpperCase(), children: [], style: {}, attrs: {}, listeners: {},
        className: "", textContent: "", innerHTML: "", title: "", value: "", checked: false,
        get firstChild() { return this.children[0] || null; },
        classList: null,
        appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
        removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); return c; },
        setAttribute(k, v) { this.attrs[k] = String(v); },
        getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
        removeAttribute(k) { delete this.attrs[k]; },
        addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
        removeEventListener() {},
        getBoundingClientRect() { return { left: 0, width: 100, top: 0, height: 50 }; },
        setPointerCapture() {}, querySelector() { return null; }, querySelectorAll() { return []; },
        getElementsByTagName() { return []; }, clientWidth: 640, isConnected: true,
    };
    const set = new Set();
    el.classList = { add: (c) => set.add(c), remove: (c) => set.delete(c), contains: (c) => set.has(c),
                     toggle: (c, on) => { if (on === undefined ? !set.has(c) : on) set.add(c); else set.delete(c); } };
    el.fire = function (type, ev) { (this.listeners[type] || []).slice().forEach((f) => f.call(this, ev || { type })); };
    return el;
}

function makeVideo(opts) {
    const v = makeEl("video");
    Object.assign(v, {
        paused: !!opts.paused, ended: false, readyState: opts.readyState === undefined ? 4 : opts.readyState,
        currentTime: opts.currentTime || 0, duration: opts.duration || 100, currentSrc: opts.src, src: opts.src,
        playbackRate: 1, defaultPlaybackRate: 1, volume: 1, muted: false, seeking: false,
        videoWidth: 640, videoHeight: 360, buffered: { length: 1, start: () => 0, end: () => 60 },
        seekable: { length: 1, start: () => 0, end: () => 100 }, error: null, playCalls: 0, loadCalls: 0,
        canPlayType: () => "maybe",
        play() { this.playCalls++; this.paused = false; return Promise.resolve(); },
        pause() { this.paused = true; },
        load() { this.loadCalls++; this.paused = true; },
    });
    return v;
}

function bytes(n) { const b = new Uint8Array(n); for (let i = 0; i < n; i++) b[i] = (i * 31 + 7) & 255; return b; }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* A scripted fetch. `plan` is a list of responders consumed per call. */
function bodyOf(data, failAfter) {
    let pos = 0, failed = false;
    return { getReader() { return {
        async read() {
            if (failAfter !== undefined && !failed && pos >= failAfter) { failed = true; throw new TypeError("network error"); }
            if (pos >= data.length) return { done: true };
            const end = Math.min(data.length, pos + 1000, failAfter !== undefined && !failed ? failAfter : data.length);
            const chunk = data.slice(pos, end); pos = end; return { done: false, value: chunk };
        },
        async cancel() {},
    }; }, cancel: async () => {} };
}
function resp(status, headers, data, failAfter) {
    const h = {}; Object.keys(headers).forEach((k) => (h[k.toLowerCase()] = headers[k]));
    return { ok: status >= 200 && status < 300, status, headers: { get: (k) => (h[k.toLowerCase()] === undefined ? null : h[k.toLowerCase()]) },
             body: bodyOf(data, failAfter) };
}

async function scenario(name, opts, run) {
    const written = []; const state = { fetches: [], removed: [], objectUrls: [] };
    const store = { data: [] };
    const document = makeEl("document");
    document.documentElement = { contains: () => true };
    document.body = makeEl("body");
    document.createElement = makeEl; document.createTextNode = (t) => ({ nodeType: 3, textContent: t });
    document.querySelector = () => null; document.getElementsByClassName = () => [];
    const win = {
        localStorage: { getItem: () => null, setItem() {} }, document, setTimeout, clearTimeout, setInterval, clearInterval,
        AbortController, XMLHttpRequest: undefined, innerHeight: 800, addEventListener() {}, removeEventListener() {},
        fetch: async (url, init) => { state.fetches.push({ url, init }); return opts.fetch(state.fetches.length - 1, url, init); },
    };
    const navigatorObj = {
        connection: opts.saveData ? { saveData: true } : undefined,
        storage: {
            persist: async () => true, estimate: async () => ({ quota: 1e12, usage: 0 }),
            getDirectory: async () => ({
                removeEntry: async (n) => { state.removed.push(n); },
                getFileHandle: async () => ({
                    createWritable: async () => { store.data = []; const w = { async write(c) { store.data.push(Buffer.from(c)); }, async close() {}, async abort() {} }; written.push(w); return w; },
                    getFile: async () => ({ size: 1 }),
                }),
            }),
        },
    };
    const urlObj = { createObjectURL: () => { const u = "blob:test/" + state.objectUrls.length; state.objectUrls.push(u); return u; }, revokeObjectURL() {} };
    const video = makeVideo(opts.video);
    const frame = makeEl("div"); frame.classList.add("filed-video-frame");
    const root = makeEl("div"); root.classList.add("filed-video-player");
    root.attrs = Object.assign({ "data-original-url": opts.video.src }, opts.video.paused ? { "data-autoplay": "0" } : {}, opts.attrs || {});
    root.getElementsByTagName = () => [video]; root.querySelector = () => frame;
    const ctx = { window: win, document, navigator: navigatorObj, URL: urlObj, console, setTimeout, clearTimeout, setInterval, clearInterval, Promise, AbortController, Date, Math, JSON, String, Number, Object, Array, RegExp, Error, TypeError, isFinite, parseInt, parseFloat };
    win.window = win; win.navigator = navigatorObj;
    new Function(...Object.keys(ctx), "with (this) {" + SCRIPT + "\n}").call(Object.assign({}, ctx, { window: win }), ...Object.keys(ctx).map((k) => ctx[k]));
    win.FiledInitVideoPlayer(root);
    const api = { video, root, frame, document, state, store, win };
    try { await run(api); console.log("ok   - " + name); }
    catch (e) { console.log("FAIL - " + name + "\n" + (e && e.stack || e)); process.exitCode = 1; }
    finally { if (root._filedDestroy) root._filedDestroy(); }
}

const FILE = bytes(25000);
const okFull = () => resp(200, { "Content-Type": "video/mp4", "Content-Length": String(FILE.length), "Accept-Ranges": "bytes" }, FILE);
const joined = (store) => Buffer.concat(store.data);

(async () => {
    await scenario("downloads whole file while PLAYING, keeps playing, then swaps on stall", {
        video: { paused: false, src: "/media?path=a.mp4" }, fetch: async () => okFull(),
    }, async ({ video, state, store, frame }) => {
        video.fire("loadedmetadata");
        await sleep(1700);
        assert.strictEqual(state.fetches.length, 1, "one background download");
        assert.strictEqual(state.fetches[0].init.priority, "auto", "playback keeps priority while playing");
        assert.ok(joined(store).equals(Buffer.from(FILE)), "complete, byte-exact file");
        assert.strictEqual(video.src, "/media?path=a.mp4", "must NOT swap mid-playback on its own");
        assert.strictEqual(video.loadCalls, 0);
        video.fire("waiting");               // starved -> use the local copy
        assert.ok(/^blob:/.test(video.src), "swapped to local copy on stall");
        video.fire("loadedmetadata");        // pendingSeek restored + resume
        assert.strictEqual(video.playCalls >= 1, true, "playback resumes after swap");
    });

    await scenario("seeking while playing uses the local copy instantly", {
        video: { paused: false, src: "/media?path=b.mp4", duration: 100 }, fetch: async () => okFull(),
    }, async ({ video, document }) => {
        video.fire("loadedmetadata");
        await sleep(1700);
        document.fire("keydown", { key: "5", preventDefault() {}, target: { tagName: "BODY" } });
        assert.ok(/^blob:/.test(video.src), "seek swapped to local file");
        video.fire("loadedmetadata");
        assert.strictEqual(video.currentTime, 50, "playhead lands on the seek target");
    });

    await scenario("PAUSED uses high priority and swaps immediately when done", {
        video: { paused: true, src: "/media?path=c.mp4" }, fetch: async () => okFull(),
    }, async ({ video, state }) => {
        video.fire("loadedmetadata");
        await sleep(600);
        assert.strictEqual(state.fetches[0].init.priority, "high");
        assert.ok(/^blob:/.test(video.src), "paused video switches to cached copy");
    });

    await scenario("dropped connection resumes with a Range request (no restart)", {
        video: { paused: true, src: "/media?path=d.mp4" },
        fetch: async (n, url, init) => n === 0 ? resp(200, { "Content-Type": "video/mp4", "Content-Length": String(FILE.length), "Accept-Ranges": "bytes" }, FILE, 9000)
            : resp(206, { "Content-Type": "video/mp4", "Content-Range": "bytes 9000-" + (FILE.length - 1) + "/" + FILE.length, "Content-Length": String(FILE.length - 9000) }, FILE.slice(9000)),
    }, async ({ video, state, store }) => {
        video.fire("loadedmetadata");
        await sleep(1600);
        assert.strictEqual(state.fetches.length, 2);
        assert.strictEqual(state.fetches[1].init.headers.Range, "bytes=9000-");
        assert.ok(joined(store).equals(Buffer.from(FILE)), "no gaps or duplicates after resume");
        assert.ok(/^blob:/.test(video.src));
    });

    await scenario("server ignoring Range restarts cleanly from zero", {
        video: { paused: true, src: "/media?path=e.mp4" },
        fetch: async (n) => n === 0 ? resp(200, { "Content-Type": "video/mp4", "Content-Length": String(FILE.length), "Accept-Ranges": "bytes" }, FILE, 7000)
            : resp(200, { "Content-Type": "video/mp4", "Content-Length": String(FILE.length), "Accept-Ranges": "bytes" }, FILE),
    }, async ({ video, store }) => {
        video.fire("loadedmetadata");
        await sleep(2600);
        assert.ok(joined(store).equals(Buffer.from(FILE)), "file rewritten from the start, byte-exact");
    });

    await scenario("live transcode stream (no length, no ranges) restarts from zero after a drop", {
        video: { paused: true, src: "/stream/abc/video.mp4" },
        fetch: async (n) => n === 0 ? resp(200, { "Content-Type": "video/mp4", "Accept-Ranges": "none" }, FILE, 6000)
            : resp(200, { "Content-Type": "video/mp4", "Accept-Ranges": "none" }, FILE),
    }, async ({ video, state, store }) => {
        video.fire("loadedmetadata");
        await sleep(2600);
        assert.strictEqual(state.fetches[1].init.headers.Range, undefined, "live streams cannot be ranged");
        assert.ok(joined(store).equals(Buffer.from(FILE)));
        assert.ok(/^blob:/.test(video.src));
    });

    await scenario("data-saver mode: no background download at all", {
        video: { paused: true, src: "/media?path=f.mp4" }, saveData: true, fetch: async () => okFull(),
    }, async ({ video, state }) => {
        video.fire("loadedmetadata");
        await sleep(500);
        assert.strictEqual(state.fetches.length, 0);
    });

    await scenario("playback gets first claim: no download until the startup buffer is in", {
        video: { paused: false, src: "/media?path=g.mp4", readyState: 1 }, fetch: async () => okFull(),
    }, async ({ video, state }) => {
        video.buffered = { length: 0, start: () => 0, end: () => 0 };
        video.fire("loadedmetadata");
        await sleep(1700);
        assert.strictEqual(state.fetches.length, 0, "still starting up -> do not compete for bandwidth");
    });
})();

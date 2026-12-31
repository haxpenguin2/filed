/* Behavioural test for the in-page upload tray (upload-manager.js): runs the real
   script against a stubbed DOM and a scripted XMLHttpRequest. No browser needed. */
"use strict";
const fs = require("fs");
const path = require("path");
const assert = require("assert");
const SCRIPT = fs.readFileSync(path.join(__dirname, "..", "..", "filed", "assets", "upload-manager.js"), "utf8");

function makeEl(tag) {
    const el = {
        tagName: String(tag).toUpperCase(), children: [], style: {}, className: "", textContent: "", title: "", attrs: {},
        appendChild(c) { this.children.push(c); c.parentNode = this; return c; },
        removeChild(c) { const i = this.children.indexOf(c); if (i >= 0) this.children.splice(i, 1); c.parentNode = null; return c; },
        get firstChild() { return this.children[0] || null; },
        setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    };
    return el;
}
function walk(node, fn) { fn(node); (node.children || []).forEach((c) => walk(c, fn)); }
function buttons(root, label) { const out = []; walk(root, (n) => { if (n.tagName === "BUTTON" && n.textContent === label) out.push(n); }); return out; }
function text(root) { const out = []; walk(root, (n) => { if (n.textContent) out.push(n.textContent); }); return out.join(" | "); }

function setup(opts) {
    opts = opts || {};
    const xhrs = []; const refreshCalls = []; const dropCalls = [];
    class FakeXHR {
        constructor() { this.upload = {}; this.headers = {}; this.readyState = 0; this.status = 0; this.responseText = ""; xhrs.push(this); }
        open(m, u) { this.method = m; this.url = u; }
        setRequestHeader(k, v) { this.headers[k] = v; }
        send(data) { this.data = data; }
        abort() { this.aborted = true; this.readyState = 4; this.status = 0; this.onreadystatechange(); }
        finish(status, body) { this.readyState = 4; this.status = status; this.responseText = body || ""; this.onreadystatechange(); }
    }
    class FakeFormData { constructor() { this.entries = []; } append(k, v, n) { this.entries.push([k, v, n]); } }
    const body = makeEl("body");
    const table = { getAttribute: (k) => (k === "data-current-path" ? opts.currentPath : null) };
    const listeners = {};
    const win = {
        XMLHttpRequest: FakeXHR, FormData: FakeFormData,
        addEventListener(t, f) { listeners[t] = f; },
        setTimeout, clearTimeout,
        __filedRefreshListing: () => { refreshCalls.push(1); return opts.refreshAccepts !== false; },
        __filedDropPrefetch: () => dropCalls.push(1),
    };
    const doc = { createElement: makeEl, body, getElementById: (id) => (id === "file-list" && opts.currentPath !== undefined ? table : null) };
    new Function("window", "document", "setTimeout", "clearTimeout", "FormData", "XMLHttpRequest", SCRIPT)(win, doc, setTimeout, clearTimeout, FakeFormData, FakeXHR);
    return { win, body, xhrs, refreshCalls, dropCalls, listeners };
}
const files = (n, size) => Array.from({ length: n }, (_, i) => ({ field: "file", file: { size: size || 1000 }, name: "f" + i + ".bin" }));
const batch = (dest, n) => ({ action: "/upload", csrf: "tok", destination: dest, fields: [["csrf", "tok"], ["path", dest]], files: files(n || 2) });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let failures = 0;
async function test(name, fn) { try { await fn(); console.log("ok   - " + name); } catch (e) { failures++; console.log("FAIL - " + name + "\n" + (e && e.stack || e)); } }

(async () => {
    await test("sends one multipart POST with the csrf header and relative file names", async () => {
        const t = setup({ currentPath: "Movies" });
        assert.strictEqual(t.win.FiledUploads.enqueue(batch("Movies", 3)), true);
        assert.strictEqual(t.xhrs.length, 1);
        const x = t.xhrs[0];
        assert.strictEqual(x.method, "POST"); assert.strictEqual(x.url, "/upload");
        assert.strictEqual(x.headers["X-Filed-CSRF"], "tok");
        assert.deepStrictEqual(x.data.entries.filter((e) => e[0] === "file").map((e) => e[2]), ["f0.bin", "f1.bin", "f2.bin"]);
        assert.ok(t.win.FiledUploads.active());
        assert.ok(/3 files/.test(text(t.body)) && /\/Movies/.test(text(t.body)));
    });

    await test("shows live percent, then refreshes the listing in place when done in the same folder", async () => {
        const t = setup({ currentPath: "Movies" });
        t.win.FiledUploads.enqueue(batch("Movies"));
        const x = t.xhrs[0];
        x.upload.onprogress({ lengthComputable: true, loaded: 500, total: 2000 });
        assert.ok(/25%/.test(text(t.body)), text(t.body));
        x.upload.onload();
        assert.ok(/Saving on the server/.test(text(t.body)));
        x.finish(200, "<html>");
        assert.strictEqual(t.refreshCalls.length, 1, "listing refreshed without a reload");
        assert.strictEqual(t.dropCalls.length, 1, "stale prefetched pages dropped");
        assert.ok(!t.win.FiledUploads.active());
    });

    await test("uploading to a different folder does not refresh this listing but offers an Open link", async () => {
        const t = setup({ currentPath: "Music" });
        t.win.FiledUploads.enqueue(batch("Movies"));
        t.xhrs[0].finish(200, "");
        assert.strictEqual(t.refreshCalls.length, 0);
        let link = null; walk(t.body, (n) => { if (n.tagName === "A") link = n; });
        assert.ok(link && link.href === "/?path=Movies");
    });

    await test("refresh is retried when the page is busy (e.g. an open editor)", async () => {
        const t = setup({ currentPath: "", refreshAccepts: false });
        t.win.FiledUploads.enqueue(batch(""));
        t.xhrs[0].finish(200, "");
        await sleep(1700);
        assert.ok(t.refreshCalls.length >= 3, "keeps trying: " + t.refreshCalls.length);
    });

    await test("batches run one at a time, in order", async () => {
        const t = setup({ currentPath: "A" });
        t.win.FiledUploads.enqueue(batch("A")); t.win.FiledUploads.enqueue(batch("A"));
        assert.strictEqual(t.xhrs.length, 1, "second is queued");
        assert.ok(/Waiting/.test(text(t.body)));
        t.xhrs[0].finish(200, "");
        assert.strictEqual(t.xhrs.length, 2, "second starts after the first finishes");
    });

    await test("server error shows the server's message and Retry re-sends the same files", async () => {
        const t = setup({ currentPath: "A" });
        t.win.FiledUploads.enqueue(batch("A"));
        t.xhrs[0].finish(400, '<p class="error">Upload destination is not a folder</p>');
        assert.ok(/not a folder/.test(text(t.body)));
        assert.strictEqual(t.refreshCalls.length, 0);
        buttons(t.body, "Retry")[0].onclick();
        assert.strictEqual(t.xhrs.length, 2);
        assert.strictEqual(t.xhrs[1].data.entries.filter((e) => e[0] === "file").length, 2);
    });

    await test("a dropped connection is reported as such", async () => {
        const t = setup({ currentPath: "A" });
        t.win.FiledUploads.enqueue(batch("A"));
        t.xhrs[0].finish(0, "");
        assert.ok(/Connection lost/.test(text(t.body)));
    });

    await test("cancel aborts the running upload and clears the row; queued next one then starts", async () => {
        const t = setup({ currentPath: "A" });
        t.win.FiledUploads.enqueue(batch("A")); t.win.FiledUploads.enqueue(batch("A"));
        buttons(t.body, "Cancel")[0].onclick();
        assert.ok(t.xhrs[0].aborted);
        assert.strictEqual(t.xhrs.length, 2, "queue moves on");
    });

    await test("leaving the page while uploading prompts; idle does not", async () => {
        const t = setup({ currentPath: "A" });
        const ev = {};
        assert.strictEqual(t.listeners.beforeunload(ev), undefined);
        t.win.FiledUploads.enqueue(batch("A"));
        const ev2 = {};
        assert.ok(/cancel/i.test(t.listeners.beforeunload(ev2)));
        assert.ok(ev2.returnValue);
    });

    await test("rejects an empty batch", async () => {
        const t = setup({ currentPath: "A" });
        assert.strictEqual(t.win.FiledUploads.enqueue({ action: "/upload", files: [] }), false);
    });
    process.exitCode = failures ? 1 : 0;
})();

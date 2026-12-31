/* Filed upload tray.
   Uploads run inside the page you are already on (no popup window). The tray is
   attached to <body>, outside the swapped #page region, so uploads keep going while
   you browse folders with soft navigation. When an upload finishes and you are
   looking at its destination folder, the listing refreshes in place. */
(function () {
    "use strict";
    if (window.FiledUploads) { return; }

    var queue = [];
    var current = null;
    var tray = null;
    var list = null;
    var nextId = 1;
    var DONE_LINGER_MS = 6000;

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) { node.className = className; }
        if (text !== undefined && text !== null) { node.textContent = text; }
        return node;
    }
    function plural(count, word) { return count + " " + word + (count === 1 ? "" : "s"); }
    function formatBytes(bytes) {
        bytes = Number(bytes) || 0;
        if (bytes < 1024) { return bytes + " B"; }
        var units = ["KB", "MB", "GB", "TB"], i = -1;
        do { bytes /= 1024; i++; } while (bytes >= 1024 && i < units.length - 1);
        return (bytes >= 100 ? Math.round(bytes) : Math.round(bytes * 10) / 10) + " " + units[i];
    }
    function formatDuration(seconds) {
        seconds = Math.max(0, Math.round(seconds));
        if (seconds < 60) { return seconds + "s"; }
        if (seconds < 3600) { return Math.floor(seconds / 60) + "m " + (seconds % 60) + "s"; }
        return Math.floor(seconds / 3600) + "h " + Math.floor((seconds % 3600) / 60) + "m";
    }
    function normalizePath(path) { return String(path || "").replace(/^\/+|\/+$/g, ""); }
    function destinationLabel(path) { return "/" + normalizePath(path); }
    function folderUrl(path) {
        path = normalizePath(path);
        return path ? "/?path=" + encodeURIComponent(path) : "/";
    }
    function currentFolderPath() {
        var table = document.getElementById("file-list");
        return table ? normalizePath(table.getAttribute("data-current-path")) : null;
    }

    function ensureTray() {
        if (tray && tray.parentNode) { return; }
        tray = el("div", "filed-upload-tray");
        tray.id = "filed-upload-tray";
        tray.setAttribute("role", "status");
        tray.setAttribute("aria-live", "polite");
        var head = el("div", "fut-head");
        head.appendChild(el("strong", "fut-title-text", "Uploads"));
        var minimize = el("button", "fut-min", "\u2013");
        minimize.type = "button";
        minimize.title = "Collapse";
        minimize.onclick = function () {
            var collapsed = tray.className.indexOf("is-collapsed") >= 0;
            tray.className = collapsed ? "filed-upload-tray" : "filed-upload-tray is-collapsed";
            minimize.textContent = collapsed ? "\u2013" : "+";
            minimize.title = collapsed ? "Collapse" : "Expand";
        };
        head.appendChild(minimize);
        tray.appendChild(head);
        list = el("div", "fut-list");
        tray.appendChild(list);
        document.body.appendChild(tray);
    }
    function removeTrayIfEmpty() {
        if (list && !list.firstChild && tray && tray.parentNode) { tray.parentNode.removeChild(tray); tray = null; list = null; }
    }

    function buildRow(job) {
        var row = el("div", "fut-row is-queued");
        job.row = row;
        job.titleNode = el("div", "fut-title");
        job.metaNode = el("div", "fut-meta");
        var track = el("div", "fut-bar");
        job.barNode = el("span");
        track.appendChild(job.barNode);
        job.actionsNode = el("div", "fut-actions");
        row.appendChild(job.titleNode);
        row.appendChild(track);
        row.appendChild(job.metaNode);
        row.appendChild(job.actionsNode);
        list.appendChild(row);
        renderRow(job);
    }
    function actionButton(label, handler, className) {
        var button = el("button", "fut-button" + (className ? " " + className : ""), label);
        button.type = "button";
        button.onclick = handler;
        return button;
    }
    function renderRow(job) {
        if (!job.row) { return; }
        var summary = plural(job.fileCount, "file") + " \u2192 " + destinationLabel(job.destination);
        job.titleNode.textContent = summary;
        job.titleNode.title = job.names;
        job.row.className = "fut-row is-" + job.state;
        job.barNode.style.width = (job.state === "done" ? 100 : job.percent) + "%";
        while (job.actionsNode.firstChild) { job.actionsNode.removeChild(job.actionsNode.firstChild); }
        if (job.state === "queued") {
            job.metaNode.textContent = "Waiting\u2026 " + formatBytes(job.totalBytes);
            job.actionsNode.appendChild(actionButton("Cancel", function () { cancel(job); }));
        } else if (job.state === "running") {
            var text = job.percent + "%";
            if (job.phase === "saving") { text = "Saving on the server\u2026"; }
            else {
                if (job.speed > 0) { text += " \u00b7 " + formatBytes(job.speed) + "/s"; }
                if (job.speed > 0 && job.total > job.loaded) { text += " \u00b7 " + formatDuration((job.total - job.loaded) / job.speed) + " left"; }
            }
            job.metaNode.textContent = text;
            job.actionsNode.appendChild(actionButton("Cancel", function () { cancel(job); }));
        } else if (job.state === "done") {
            job.metaNode.textContent = "Uploaded " + formatBytes(job.totalBytes);
            if (currentFolderPath() !== normalizePath(job.destination)) {
                var open = el("a", "fut-button", "Open");
                open.href = folderUrl(job.destination);
                job.actionsNode.appendChild(open);
            }
        } else if (job.state === "error") {
            job.metaNode.textContent = job.error || "Upload failed.";
            job.actionsNode.appendChild(actionButton("Retry", function () { retry(job); }));
            job.actionsNode.appendChild(actionButton("Dismiss", function () { dismiss(job); }, "is-quiet"));
        }
    }
    function dismiss(job) {
        if (job.timer) { window.clearTimeout(job.timer); job.timer = null; }
        if (job.row && job.row.parentNode) { job.row.parentNode.removeChild(job.row); }
        job.row = null;
        removeTrayIfEmpty();
    }

    function removeFromQueue(job) {
        var i;
        for (i = 0; i < queue.length; i++) { if (queue[i] === job) { queue.splice(i, 1); return true; } }
        return false;
    }
    function cancel(job) {
        if (job === current && job.xhr) {
            job.cancelled = true;
            try { job.xhr.abort(); } catch (ignore) {}
            return;
        }
        removeFromQueue(job);
        dismiss(job);
    }
    function retry(job) {
        job.state = "queued";
        job.percent = 0; job.loaded = 0; job.speed = 0; job.error = "";
        queue.push(job);
        renderRow(job);
        pump();
    }

    function responseErrorMessage(xhr) {
        var text = "";
        try { text = String(xhr.responseText || ""); } catch (ignore) {}
        var match = /<p class="error">([^<]{1,300})<\/p>/.exec(text);
        if (match) {
            return match[1].replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">")
                .replace(/&quot;/g, "\"").replace(/&#x27;|&#39;/g, "'");
        }
        if (xhr.status === 413) { return "The server refused the upload because it is too large."; }
        if (xhr.status === 401 || xhr.status === 403) { return "You are not allowed to upload here. Sign in again and retry."; }
        return "Upload failed (HTTP " + xhr.status + ").";
    }

    function afterSuccess(job) {
        try { if (typeof window.__filedDropPrefetch === "function") { window.__filedDropPrefetch(); } } catch (ignore) {}
        if (currentFolderPath() === normalizePath(job.destination) && typeof window.__filedRefreshListing === "function") {
            /* The listing may be mid-interaction; try again shortly if it declines. */
            var attempts = 0;
            (function tryRefresh() {
                var refreshed = false;
                try { refreshed = window.__filedRefreshListing() !== false; } catch (ignore2) {}
                if (!refreshed && attempts++ < 20) { window.setTimeout(tryRefresh, 750); }
            }());
        }
        renderRow(job);
        job.timer = window.setTimeout(function () { dismiss(job); }, DONE_LINGER_MS);
    }

    function run(job) {
        current = job;
        job.state = "running";
        job.phase = "sending";
        job.percent = 0; job.loaded = 0; job.total = job.totalBytes; job.speed = 0;
        renderRow(job);
        var data = new FormData();
        var i;
        for (i = 0; i < job.fields.length; i++) { data.append(job.fields[i][0], job.fields[i][1]); }
        for (i = 0; i < job.files.length; i++) { data.append(job.files[i].field, job.files[i].file, job.files[i].name); }
        var xhr = new XMLHttpRequest();
        job.xhr = xhr;
        xhr.open("POST", job.action, true);
        if (job.csrf) { xhr.setRequestHeader("X-Filed-CSRF", job.csrf); }
        var lastTime = new Date().getTime(), lastLoaded = 0;
        xhr.upload.onprogress = function (event) {
            var now = new Date().getTime();
            if (event.lengthComputable && event.total > 0) {
                job.loaded = event.loaded; job.total = event.total;
                job.percent = Math.min(99, Math.floor(event.loaded * 100 / event.total));
            }
            if (now - lastTime >= 700) {
                var rate = (job.loaded - lastLoaded) * 1000 / (now - lastTime);
                job.speed = job.speed ? job.speed * 0.6 + rate * 0.4 : rate;
                lastTime = now; lastLoaded = job.loaded;
            }
            renderRow(job);
        };
        xhr.upload.onload = function () { job.phase = "saving"; job.percent = 100; renderRow(job); };
        xhr.onreadystatechange = function () {
            if (xhr.readyState !== 4) { return; }
            job.xhr = null;
            current = null;
            if (job.cancelled) { dismiss(job); }
            else if (xhr.status >= 200 && xhr.status < 400) {
                job.state = "done"; job.percent = 100;
                afterSuccess(job);
            } else {
                job.state = "error";
                job.error = xhr.status === 0 ? "Connection lost. The upload did not finish." : responseErrorMessage(xhr);
                renderRow(job);
            }
            pump();
        };
        xhr.send(data);
    }
    function pump() {
        if (current || !queue.length) { return; }
        run(queue.shift());
    }

    /* batch: {action, csrf, destination, fields: [[name, value]...], files: [{field, file, name}...]} */
    function enqueue(batch) {
        if (!window.XMLHttpRequest || !window.FormData) { return false; }
        if (!batch || !batch.files || !batch.files.length) { return false; }
        ensureTray();
        var total = 0, i, names = [];
        for (i = 0; i < batch.files.length; i++) {
            total += Number(batch.files[i].file && batch.files[i].file.size) || 0;
            if (names.length < 12) { names.push(batch.files[i].name); }
        }
        var job = {
            id: nextId++, action: batch.action, csrf: batch.csrf || "", destination: batch.destination || "",
            fields: batch.fields || [], files: batch.files, fileCount: batch.files.length, totalBytes: total,
            names: names.join("\n") + (batch.files.length > names.length ? "\n\u2026" : ""),
            state: "queued", percent: 0, loaded: 0, total: total, speed: 0, error: "", row: null, xhr: null
        };
        buildRow(job);
        queue.push(job);
        pump();
        return true;
    }
    function active() { return !!current || queue.length > 0; }

    window.addEventListener("beforeunload", function (event) {
        if (!active()) { return undefined; }
        var message = "Uploads are still in progress. Leaving now will cancel them.";
        event.returnValue = message;
        return message;
    }, false);

    window.FiledUploads = { enqueue: enqueue, active: active };
}());

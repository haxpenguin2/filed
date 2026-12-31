(function () {
    "use strict";
    var PREF_KEY = "filed-video-prefs.v1";
    var CHAT_PREF_KEY = "filed-chat-video-prefs.v1";
    var RESUME_KEY = "filed-video-resume.v1";
    var SPEEDS = [0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];
    var QUALITIES = [["auto", "Auto (network)"], ["original", "Original"], ["1080p", "1080p"], ["720p", "720p"], ["480p", "480p"], ["360p", "360p"], ["240p", "240p"], ["webm", "WebM compatibility"]];
    var AUTO_QUALITY_ORDER = ["240p", "360p", "480p", "720p", "1080p"];
    var STARTUP_BUFFER_SECONDS = 6;
    var ICONS = {
        play: '<svg viewBox="0 0 24 24"><path d="M7 4.5v15l13-7.5z"/></svg>',
        pause: '<svg viewBox="0 0 24 24"><path d="M6 4.5h4.2v15H6zM13.8 4.5H18v15h-4.2z"/></svg>',
        prev: '<svg viewBox="0 0 24 24"><path d="M6 5h2.2v14H6zM9.5 12L19 5v14z"/></svg>',
        next: '<svg viewBox="0 0 24 24"><path d="M15.8 5H18v14h-2.2zM14.5 12L5 19V5z"/></svg>',
        volume: '<svg viewBox="0 0 24 24"><path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM14.5 8.5a5 5 0 010 7l-1.4-1.4a3 3 0 000-4.2zM17.3 5.7a9 9 0 010 12.6l-1.4-1.4a7 7 0 000-9.8z"/></svg>',
        muted: '<svg viewBox="0 0 24 24"><path d="M4 9.5v5h3.5L12 18.5v-13L7.5 9.5zM15 9.4l1.4-1.4 2.1 2.1 2.1-2.1L22 9.4 19.9 11.5 22 13.6l-1.4 1.4-2.1-2.1-2.1 2.1-1.4-1.4 2.1-2.1z"/></svg>',
        pip: '<svg viewBox="0 0 24 24"><path d="M4 5h16v7h-2V7H6v10h5v2H4zM12 14h8v6h-8z"/></svg>',
        fullscreen: '<svg viewBox="0 0 24 24"><path d="M4 4h6v2H6v4H4zM14 4h6v6h-2V6h-4zM4 14h2v4h4v2H4zM18 14h2v6h-6v-2h4z"/></svg>',
        exitfs: '<svg viewBox="0 0 24 24"><path d="M8 4h2v6H4V8h4zM14 4h2v4h4v2h-6zM4 14h6v6H8v-4H4zM14 14h6v2h-4v4h-2z"/></svg>',
        gear: '<svg viewBox="0 0 24 24"><path d="M12 8.5a3.5 3.5 0 100 7 3.5 3.5 0 000-7zm8 4.5l-1.9.4a6.9 6.9 0 01-.7 1.7l1 1.6-1.4 1.4-1.6-1a6.9 6.9 0 01-1.7.7L13 20h-2l-.4-1.9a6.9 6.9 0 01-1.7-.7l-1.6 1-1.4-1.4 1-1.6a6.9 6.9 0 01-.7-1.7L4 13v-2l1.9-.4c.2-.6.4-1.2.7-1.7l-1-1.6 1.4-1.4 1.6 1c.5-.3 1.1-.5 1.7-.7L11 4h2l.4 1.9c.6.2 1.2.4 1.7.7l1.6-1 1.4 1.4-1 1.6c.3.5.5 1.1.7 1.7L20 11z"/></svg>',
        replay: '<svg viewBox="0 0 24 24"><path d="M12 5V2L7 6.5 12 11V8a5 5 0 11-5 5H5a7 7 0 107-8z"/></svg>'
    };

    function readJson(key, fallback) {
        try { var raw = window.localStorage.getItem(key); return raw ? JSON.parse(raw) : fallback; } catch (ignore) { return fallback; }
    }
    function writeJson(key, value) {
        try { window.localStorage.setItem(key, JSON.stringify(value)); } catch (ignore) {}
    }
    function normalizedPrefs(value) {
        if (typeof value !== "object" || !value) value = {};
        if (value.autoplay === undefined) value.autoplay = true;
        if (value.autonext === undefined) value.autonext = true;
        if (typeof value.volume !== "number") value.volume = 1;
        if (typeof value.muted !== "boolean") value.muted = false;
        if (typeof value.speed !== "number") value.speed = 1;
        if (value.fit !== "contain" && value.fit !== "cover" && value.fit !== "fill") value.fit = "contain";
        return value;
    }
    var prefs = normalizedPrefs(readJson(PREF_KEY, {}));

    function create(tag, cls, value) {
        var node = document.createElement(tag);
        if (cls) node.className = cls;
        if (value !== undefined) node.appendChild(document.createTextNode(value));
        return node;
    }
    function iconButton(name, label, extraClass) {
        var button = create("button", "filed-vbtn" + (extraClass ? " " + extraClass : ""));
        button.type = "button";
        button.setAttribute("aria-label", label);
        button.title = label;
        button.innerHTML = ICONS[name];
        return button;
    }
    function setIcon(button, name) { button.innerHTML = ICONS[name]; }
    function formatTime(value) {
        value = Math.max(0, Math.floor(Number(value) || 0));
        var hours = Math.floor(value / 3600), minutes = Math.floor((value % 3600) / 60), seconds = value % 60;
        function pad(number) { return number < 10 ? "0" + number : String(number); }
        return hours ? hours + ":" + pad(minutes) + ":" + pad(seconds) : minutes + ":" + pad(seconds);
    }
    function clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }
    function inside(node, className, stop) {
        while (node && node !== stop && node !== document) {
            if (node.classList && node.classList.contains(className)) return true;
            node = node.parentNode;
        }
        return false;
    }

    // Resume positions: one JSON object, newest 200 entries kept.
    function loadResume(key) {
        var all = readJson(RESUME_KEY, {});
        return all && all[key] ? all[key] : null;
    }
    function storeResume(key, time, total) {
        var all = readJson(RESUME_KEY, {});
        if (!all || typeof all !== "object") all = {};
        if (time === null) delete all[key];
        else all[key] = {t: Math.floor(time), d: Math.floor(total || 0), at: new Date().getTime()};
        var keys = Object.keys(all);
        if (keys.length > 200) {
            keys.sort(function (a, b) { return (all[a].at || 0) - (all[b].at || 0); });
            for (var i = 0; i < keys.length - 200; i++) delete all[keys[i]];
        }
        writeJson(RESUME_KEY, all);
    }

    var activePlayer = null;
    var keyOwner = null;
    var removalObserver = null;

    function destroyPlayer(root) {
        if (root && typeof root._filedDestroy === "function") root._filedDestroy();
    }
    function destroyRemoved(node) {
        if (!node || node.nodeType !== 1) return;
        var found = [];
        if (node.classList && node.classList.contains("filed-video-player")) found.push(node);
        if (node.querySelectorAll) {
            var inner = node.querySelectorAll(".filed-video-player");
            for (var i = 0; i < inner.length; i++) found.push(inner[i]);
        }
        for (var j = 0; j < found.length; j++) {
            /* A node that was removed and put straight back (the chat keeps
               loaded videos across a transcript re-render) is still alive. */
            if (document.documentElement.contains(found[j])) continue;
            destroyPlayer(found[j]);
        }
    }
    function watchForRemoval() {
        if (removalObserver || typeof window.MutationObserver !== "function" || !document.body) return;
        removalObserver = new window.MutationObserver(function (records) {
            for (var r = 0; r < records.length; r++) {
                for (var n = 0; n < records[r].removedNodes.length; n++) destroyRemoved(records[r].removedNodes[n]);
            }
        });
        removalObserver.observe(document.body, {childList: true, subtree: true});
    }

    function init(root) {
        if (!root || root.getAttribute("data-filed-player-ready") === "1") return;
        var video = root.getElementsByTagName("video")[0];
        if (!video) return;
        root.setAttribute("data-filed-player-ready", "1");
        var frame = root.querySelector ? root.querySelector(".filed-video-frame") : null;
        if (!frame) frame = video.parentNode;
        var startUrl = root.getAttribute("data-start-url") || "";
        var original = root.getAttribute("data-original-url") || video.currentSrc || video.src;
        var transcodeOnUnsupported = root.getAttribute("data-transcode-on-unsupported") === "1";
        var sourceMime = (root.getAttribute("data-source-mime") || "").toLowerCase().split(";")[0];
        var sourceUnsupported = transcodeOnUnsupported && sourceMime && video.canPlayType && !video.canPlayType(sourceMime);
        var isChatPlayer = !!(root.classList && root.classList.contains("chat-video-player"));
        /* Chat attachments must not inherit a mute state saved by a standalone
           preview. Keep their volume/mute controls independent, and start them
           with sound enabled unless the chat player itself was muted. */
        var playerPrefs = isChatPlayer ? normalizedPrefs(readJson(CHAT_PREF_KEY, {})) : prefs;
        function savePlayerPrefs() { writeJson(isChatPlayer ? CHAT_PREF_KEY : PREF_KEY, playerPrefs); }
        var autoplayDisabled = root.getAttribute("data-autoplay") === "0";
        /* Chat videos are built only after the reader clicks them
           (data-click-started), so that click itself is the "play" request. */
        var clickStarted = root.getAttribute("data-click-started") === "1";
        var autoplayEnabled = clickStarted || (!autoplayDisabled && !!playerPrefs.autoplay);
        var destroyed = false;
        var documentListeners = [];
        function listen(target, type, handler) {
            target.addEventListener(type, handler, false);
            documentListeners.push([target, type, handler]);
        }
        var nextUrl = root.getAttribute("data-next-url") || "";
        var nextTitle = root.getAttribute("data-next-title") || "";
        var prevUrl = root.getAttribute("data-prev-url") || "";
        var titleText = root.getAttribute("data-title") || "Video";
        var playerId = root.getAttribute("data-player-id") || ("p" + String(new Date().getTime()) + String(Math.random()).slice(2, 18));
        root.setAttribute("data-player-id", playerId);
        var resumeKey = isChatPlayer ? ("chat:" + original) : original;
        var progressUrl = root.getAttribute("data-progress-url") || "";
        var progressCsrf = root.getAttribute("data-progress-csrf") || "";
        var lastRemoteSave = 0;

        root.classList.add("filed-vplayer");
        frame.classList.add("filed-vframe");
        frame.setAttribute("tabindex", "-1");
        video.controls = false;
        video.removeAttribute("controls");
        video.setAttribute("playsinline", "playsinline");
        video.defaultPlaybackRate = playerPrefs.speed;
        video.playbackRate = playerPrefs.speed;
        video.volume = clamp(playerPrefs.volume, 0, 1);
        video.muted = !!playerPrefs.muted;
        /* Ask the browser to download as much of the media as its buffering policy
           allows. Chat attachments are only initialized after their Load click. */
        video.preload = "auto";

        // ---------- interface ----------
        var spinner = create("div", "filed-vspinner");
        var spinnerIcon = document.createElement("img");
        var iconLink = document.querySelector ? document.querySelector('link[rel~="icon"]') : null;
        spinnerIcon.src = (iconLink && iconLink.getAttribute("href")) || "/favicon.png";
        spinnerIcon.alt = ""; spinnerIcon.setAttribute("aria-hidden", "true"); spinnerIcon.draggable = false;
        spinner.appendChild(spinnerIcon);
        var bigPlay = create("button", "filed-vbig");
        bigPlay.type = "button"; bigPlay.setAttribute("aria-label", "Play"); bigPlay.innerHTML = ICONS.play;
        var chip = create("div", "filed-vchip"); chip.style.display = "none";
        var toastBox = create("div", "filed-vtoast"); toastBox.style.display = "none";
        var upNext = create("div", "filed-vupnext"); upNext.style.display = "none";

        var bar = create("div", "filed-vbar");
        var timeline = create("div", "filed-vtl");
        timeline.setAttribute("role", "slider"); timeline.setAttribute("aria-label", "Seek"); timeline.setAttribute("tabindex", "0");
        var tlBuffer = create("div", "filed-vtl-buffer"), tlPlayed = create("div", "filed-vtl-played"), tlThumb = create("div", "filed-vtl-thumb"), tlTip = create("div", "filed-vtl-tip");
        tlTip.style.display = "none";
        timeline.appendChild(tlBuffer); timeline.appendChild(tlPlayed); timeline.appendChild(tlThumb); timeline.appendChild(tlTip);

        var row = create("div", "filed-vrow");
        var playButton = iconButton("play", "Play (k)");
        var prevButton = iconButton("prev", "Previous video (p)");
        var nextButton = iconButton("next", "Next video (n)");
        var muteButton = iconButton("volume", "Mute (m)");
        var volume = document.createElement("input");
        volume.type = "range"; volume.min = "0"; volume.max = "1"; volume.step = "0.05"; volume.className = "filed-vvolume"; volume.setAttribute("aria-label", "Volume");
        volume.value = String(video.muted ? 0 : video.volume);
        var timeLabel = create("span", "filed-vtime", "0:00 / --:--");
        var cacheLabel = create("span", "filed-vcache"); cacheLabel.style.display = "none";
        var spacer = create("span", "filed-vspacer");
        var speedButton = create("button", "filed-vbtn filed-vtext", "1×"); speedButton.type = "button"; speedButton.title = "Playback speed (< and >)"; speedButton.setAttribute("aria-label", "Playback speed");
        var settingsButton = iconButton("gear", "Settings");
        var pipButton = iconButton("pip", "Picture in picture (i)");
        var fullButton = iconButton("fullscreen", "Fullscreen (f)");
        if (!prevUrl) prevButton.style.display = "none";
        if (!nextUrl) nextButton.style.display = "none";
        if (!(document.pictureInPictureEnabled && video.requestPictureInPicture)) pipButton.style.display = "none";
        row.appendChild(playButton); row.appendChild(prevButton); row.appendChild(nextButton); row.appendChild(muteButton); row.appendChild(volume);
        row.appendChild(timeLabel); row.appendChild(cacheLabel); row.appendChild(spacer); row.appendChild(speedButton); row.appendChild(settingsButton); row.appendChild(pipButton); row.appendChild(fullButton);
        bar.appendChild(timeline); bar.appendChild(row);

        var menu = create("div", "filed-vmenu"); menu.style.display = "none";
        function menuRow(label, control) {
            var line = create("label", "filed-vmenu-row"); line.appendChild(create("span", "", label)); line.appendChild(control); menu.appendChild(line); return line;
        }
        var qualitySelect = document.createElement("select");
        for (var q = 0; q < QUALITIES.length; q++) { var opt = document.createElement("option"); opt.value = QUALITIES[q][0]; opt.appendChild(document.createTextNode(QUALITIES[q][1])); qualitySelect.appendChild(opt); }
        var qualityRow = menuRow("Quality", qualitySelect);
        if (!startUrl) qualityRow.style.display = "none";
        var speedSelect = document.createElement("select");
        for (var s = 0; s < SPEEDS.length; s++) { var so = document.createElement("option"); so.value = String(SPEEDS[s]); so.appendChild(document.createTextNode(SPEEDS[s] + "×")); speedSelect.appendChild(so); }
        menuRow("Speed", speedSelect);
        /* How fullscreen handles a screen whose shape differs from the video's. */
        var FIT_MODES = [["contain", "Fit (black bars)"], ["cover", "Fill (crop edges)"], ["fill", "Stretch"]];
        var fitSelect = document.createElement("select");
        for (var fm = 0; fm < FIT_MODES.length; fm++) { var fo = document.createElement("option"); fo.value = FIT_MODES[fm][0]; fo.appendChild(document.createTextNode(FIT_MODES[fm][1])); fitSelect.appendChild(fo); }
        fitSelect.value = playerPrefs.fit;
        menuRow("Fullscreen shape (z)", fitSelect);
        var autoplayBox = document.createElement("input"); autoplayBox.type = "checkbox"; autoplayBox.checked = !!playerPrefs.autoplay;
        var autoplayRow = menuRow("Autoplay videos", autoplayBox);
        if (autoplayDisabled) autoplayRow.style.display = "none";
        var autonextBox = document.createElement("input"); autonextBox.type = "checkbox"; autonextBox.checked = !!playerPrefs.autonext;
        var autonextRow = menuRow("Play next video automatically", autonextBox);
        if (!nextUrl) autonextRow.style.display = "none";

        frame.appendChild(video);
        frame.appendChild(spinner); frame.appendChild(bigPlay); frame.appendChild(chip); frame.appendChild(toastBox); frame.appendChild(upNext); frame.appendChild(menu); frame.appendChild(bar);

        // ---------- state ----------
        var duration = 0, offset = 0, activeQuality = "original";
        var pendingPlay = false, pendingSeek = null, pollTimer = null, requestGeneration = 0;
        var playbackIntent = false;
        var fallbackTried = false, autoDowngraded = false, stallStart = 0, stalls = [], lastSeekAt = 0;
        var scrubbing = false, scrubTime = 0, idleTimer = null, toastTimer = null, resumeTimer = null, countdownTimer = null;
        var resumedFrom = null, wakeLock = null, lastTap = null, tapTimer = null, lastPointerType = "mouse", chipTimer = null;
        var autoQualityEnabled = false, autoQualityOverride = "", bufferWaitTimer = null;
        var pausedPreloadGeneration = 0;
        var pausedPreload = {
            generation: 0, url: "", fileName: "", controller: null, writer: null,
            objectUrl: "", complete: false, activated: false, started: false
        };
        var pausedPreloadTimer = null;
        var activeStreamStatusUrl = "";
        var activeStreamOffset = 0;
        var activeStreamDuration = 0;
        var streamWorkerRetryUsed = false;

        function removePausedPreloadFile(fileName) {
            if (!fileName || !navigator.storage || typeof navigator.storage.getDirectory !== "function") return;
            try {
                navigator.storage.getDirectory().then(function (directory) {
                    return directory.removeEntry(fileName);
                }).catch(function () {});
            } catch (ignore) {}
        }

        function cancelPausedPreload() {
            var old = pausedPreload;
            pausedPreloadGeneration++;
            if (pausedPreloadTimer) window.clearTimeout(pausedPreloadTimer);
            pausedPreloadTimer = null;
            if (old.statusTimer) window.clearTimeout(old.statusTimer);
            if (old.controller) {
                try { old.controller.abort(); } catch (ignore) {}
            }
            var abortWrite = Promise.resolve();
            if (old.writer && typeof old.writer.abort === "function") {
                try { abortWrite = old.writer.abort().catch(function () {}); } catch (ignoreTwo) {}
            }
            if (old.objectUrl) {
                try { URL.revokeObjectURL(old.objectUrl); } catch (ignoreThree) {}
            }
            if (old.fileName) abortWrite.then(function () { removePausedPreloadFile(old.fileName); });
            pausedPreload = {
                generation: pausedPreloadGeneration, url: "", fileName: "", controller: null,
                writer: null, objectUrl: "", complete: false, activated: false, started: false
            };
            renderCache();
        }

        /* Swap the element over to the fully downloaded local copy. Always
           allowed while paused; while playing only when the caller says so
           (a seek, or a stall where the local copy is strictly better). The
           swap keeps the playhead and, if we were playing, resumes playing. */
        function activatePausedPreload(whilePlaying, localTarget) {
            var state = pausedPreload;
            if (destroyed || video.ended || !state.complete || !state.objectUrl || state.activated) return false;
            if (!video.paused && !whilePlaying) return false;
            var wasPlaying = !video.paused;
            var localPosition = localTarget !== undefined && localTarget !== null
                ? Math.max(0, Number(localTarget) || 0)
                : Math.max(0, Number(video.currentTime) || 0);
            var restoreRate = Number(video.playbackRate) || 1;
            state.activated = true;
            pendingSeek = localPosition;
            if (wasPlaying) { pendingPlay = true; playbackIntent = true; frame.classList.add("is-loading"); }
            video.playbackRate = restoreRate;
            video.src = state.objectUrl;
            video.preload = "auto";
            video.load();
            renderCache();
            return true;
        }

        function renderCache() {
            var state = pausedPreload;
            var text = "", title = "";
            if (state && state.objectUrl && state.complete) {
                text = "Cached";
                title = "The whole video is saved on this device: seeking is instant and playback cannot stall.";
            } else if (state && state.started && !state.complete) {
                var total = Number(state.streamDuration) || 0;
                var percent = 0;
                if (state.totalBytes > 0) percent = state.downloadedBytes / state.totalBytes * 100;
                else if (total > 0) percent = (Number(state.bufferedSeconds) || 0) / total * 100;
                text = percent > 0 ? "Caching " + Math.min(99, Math.floor(percent)) + "%" : "Caching…";
                title = "Downloading the whole video in the background so it can never stall.";
            }
            cacheLabel.textContent = text;
            cacheLabel.title = title;
            cacheLabel.style.display = text ? "" : "none";
        }

        function updatePausedPreloadProgress(state) {
            if (!state || state.generation !== pausedPreloadGeneration) return;
            var estimated = Number(state.bufferedSeconds) || 0;
            var remaining = Math.max(0, Number(state.streamDuration) || 0);
            if (state.totalBytes > 0 && remaining > 0) {
                estimated = Math.max(estimated, remaining * clamp(state.downloadedBytes / state.totalBytes, 0, 1));
            } else if (state.serverOutputBytes > 0 && state.serverEncodedSeconds > 0) {
                var arrivedFraction = clamp(state.downloadedBytes / state.serverOutputBytes, 0, 1);
                estimated = Math.max(estimated, state.serverEncodedSeconds * arrivedFraction);
            }
            if (state.complete && remaining > 0) estimated = remaining;
            state.bufferedSeconds = clamp(estimated, 0, remaining || estimated);
            /* Chunks arrive many times a second; repaint a few times a second. */
            var now = new Date().getTime();
            if (state.complete || now - (state.lastPaint || 0) >= 200) {
                state.lastPaint = now;
                renderTimeline();
                renderCache();
            }
        }

        function pollPausedPreloadStatus(state) {
            if (!state || !state.statusUrl || state.statusTimer || state.complete ||
                    state.generation !== pausedPreloadGeneration || destroyed) return;
            request(state.statusUrl, function (code, payload) {
                if (state.generation !== pausedPreloadGeneration || destroyed) return;
                if (code === 200 && payload && payload.ok) {
                    state.serverEncodedSeconds = Math.max(0, Number(payload.encoded_seconds) || 0);
                    state.serverOutputBytes = Math.max(0, Number(payload.output_bytes) || 0);
                    if (payload.status === "ready" && state.streamDuration > 0) {
                        state.serverEncodedSeconds = state.streamDuration;
                    }
                    updatePausedPreloadProgress(state);
                }
                if (!state.complete && (!payload || (payload.status !== "ready" && payload.status !== "error"))) {
                    state.statusTimer = window.setTimeout(function () {
                        state.statusTimer = null;
                        pollPausedPreloadStatus(state);
                    }, 900);
                }
            });
        }

        function preloadAllowed() {
            var connection = navigator.connection || navigator.mozConnection || navigator.webkitConnection || null;
            /* Respect the browser's "data saver" switch. */
            return !(connection && connection.saveData);
        }
        function delay(ms, signal) {
            return new Promise(function (resolve, reject) {
                var timer = window.setTimeout(resolve, ms);
                if (signal) signal.addEventListener("abort", function () {
                    window.clearTimeout(timer);
                    var abort = new Error("Preload cancelled"); abort.name = "AbortError"; reject(abort);
                }, false);
            });
        }

        /* Downloads the entire (original or transcoded) video into the browser's
           private file system, in the background, as fast as the connection
           allows. It starts as soon as playback is healthy (not only while
           paused), survives dropped connections, and is swapped in on pause, on
           seek, and on any stall. */
        async function startPausedPreload() {
            if (destroyed || video.ended || pausedPreload.started) return;
            var url = video.currentSrc || video.src || original;
            if (!url || /^blob:/i.test(url)) return;
            if (!preloadAllowed()) return;
            if (!navigator.storage || typeof navigator.storage.getDirectory !== "function" ||
                    typeof window.fetch !== "function" || typeof window.AbortController !== "function") return;
            if (pausedPreload.complete) { activatePausedPreload(); return; }

            var fileExtension = activeQuality === "webm" ? "webm" : "mp4";
            if (activeQuality === "original") {
                var sourcePath = String(url).split(/[?#]/)[0];
                var extensionMatch = /\.([A-Za-z0-9]{1,5})$/.exec(sourcePath);
                if (extensionMatch) fileExtension = extensionMatch[1].toLowerCase();
                else if (sourceMime === "video/webm") fileExtension = "webm";
                else if (sourceMime === "video/ogg" || sourceMime === "application/ogg") fileExtension = "ogv";
                else if (sourceMime === "video/quicktime") fileExtension = "mov";
                else if (sourceMime === "video/x-msvideo") fileExtension = "avi";
                else if (sourceMime === "video/x-matroska") fileExtension = "mkv";
            }
            var state = {
                generation: ++pausedPreloadGeneration, url: url,
                fileName: "filed-video-preload-" + playerId.replace(/[^A-Za-z0-9_-]/g, "") + "-" + String(new Date().getTime()) + "." + fileExtension,
                controller: new window.AbortController(), writer: null,
                objectUrl: "", complete: false, activated: false, started: true,
                totalBytes: 0, downloadedBytes: 0, bufferedSeconds: 0,
                serverEncodedSeconds: 0, serverOutputBytes: 0,
                statusUrl: activeStreamStatusUrl,
                streamOffset: activeStreamOffset,
                streamDuration: activeStreamDuration || Math.max(0, (duration || Number(video.duration) || 0) - activeStreamOffset),
                statusTimer: null, lastPaint: 0
            };
            pausedPreload = state;
            renderCache();
            function cancelled() { return state.generation !== pausedPreloadGeneration || destroyed; }
            var reader = null;
            var writer = null;
            var handle = null;
            try {
                if (navigator.storage.persist) {
                    try { await navigator.storage.persist(); } catch (ignorePersist) {}
                }
                var directory = await navigator.storage.getDirectory();
                handle = await directory.getFileHandle(state.fileName, { create: true });
                var downloaded = 0, failures = 0, rangeCapable = false, finished = false, checkedStorage = false;
                while (!finished) {
                    var resuming = downloaded > 0 && rangeCapable;
                    var headers = {};
                    if (resuming) headers.Range = "bytes=" + downloaded + "-";
                    try {
                        var response = await window.fetch(url, {
                            method: "GET", credentials: "same-origin", cache: "no-store",
                            signal: state.controller.signal, headers: headers,
                            priority: video.paused ? "high" : "auto"
                        });
                        if (cancelled()) throw new Error("Preload cancelled");
                        if (!response || !response.ok || !response.body || typeof response.body.getReader !== "function") {
                            throw new Error("The media source could not be preloaded");
                        }
                        var responseMime = String(response.headers.get("Content-Type") || "").split(";")[0].trim().toLowerCase();
                        if (responseMime === "text/html" || responseMime === "application/json") {
                            throw new Error("The media request did not return a video file");
                        }
                        if (resuming) {
                            var rangeStart = /^bytes\s+(\d+)-/i.exec(String(response.headers.get("Content-Range") || ""));
                            if (response.status !== 206 || !rangeStart || Number(rangeStart[1]) !== downloaded) {
                                /* The server ignored the range: start the file over. */
                                if (writer) { try { await writer.abort(); } catch (ignoreAbort) {} writer = null; state.writer = null; }
                                downloaded = 0; state.downloadedBytes = 0; rangeCapable = false;
                                try { await response.body.cancel(); } catch (ignoreCancel) {}
                                continue;
                            }
                        } else {
                            var contentLength = Number(response.headers.get("Content-Length") || 0);
                            state.totalBytes = contentLength > 0 ? contentLength : 0;
                            rangeCapable = contentLength > 0 && /bytes/i.test(String(response.headers.get("Accept-Ranges") || "")) &&
                                response.status === 200;
                            if (state.statusUrl) pollPausedPreloadStatus(state);
                            if (contentLength > 0 && !checkedStorage && navigator.storage.estimate) {
                                checkedStorage = true;
                                var estimate = await navigator.storage.estimate();
                                var freeBytes = Math.max(0, Number(estimate.quota || 0) - Number(estimate.usage || 0));
                                if (freeBytes > 0 && contentLength > Math.max(0, freeBytes - 8 * 1024 * 1024)) {
                                    throw new Error("Not enough browser storage to preload the whole video");
                                }
                            }
                            if (writer) { try { await writer.abort(); } catch (ignoreAbortTwo) {} }
                            writer = await handle.createWritable({ keepExistingData: false });
                            state.writer = writer;
                        }
                        reader = response.body.getReader();
                        while (true) {
                            var part = await reader.read();
                            if (part.done) break;
                            if (cancelled()) throw new Error("Preload cancelled");
                            if (part.value && part.value.byteLength) {
                                await writer.write(part.value);
                                downloaded += part.value.byteLength;
                                state.downloadedBytes = downloaded;
                                updatePausedPreloadProgress(state);
                            }
                        }
                        reader = null;
                        if (state.totalBytes > 0 && downloaded < state.totalBytes && rangeCapable) {
                            throw new Error("The video download ended early");
                        }
                        finished = true;
                    } catch (attemptError) {
                        if (reader) { try { await reader.cancel(); } catch (ignoreReader) {} reader = null; }
                        if (cancelled() || !attemptError || attemptError.name === "AbortError" ||
                                String(attemptError.message || attemptError) === "Preload cancelled") throw attemptError;
                        /* Fatal conditions are not worth retrying. */
                        if (/storage|did not return a video|could not be preloaded/i.test(String(attemptError.message || ""))) throw attemptError;
                        failures++;
                        if (failures > 4) throw attemptError;
                        if (!rangeCapable) {
                            /* A live transcode stream cannot be resumed; start over. */
                            downloaded = 0; state.downloadedBytes = 0;
                            if (writer) { try { await writer.abort(); } catch (ignoreAbortThree) {} writer = null; state.writer = null; }
                        }
                        await delay(Math.min(8000, 700 * Math.pow(2, failures - 1)), state.controller.signal);
                    }
                }
                if (!downloaded) throw new Error("The video download was empty");
                await writer.close();
                state.writer = null;
                if (cancelled()) throw new Error("Preload cancelled");
                var file = await handle.getFile();
                /* Use the OPFS File directly. Wrapping it in a new Blob can copy
                   a multi-gigabyte video into memory; the filename extension
                   lets the browser infer the media type without that copy. */
                state.objectUrl = URL.createObjectURL(file);
                state.complete = true;
                if (state.statusTimer) { window.clearTimeout(state.statusTimer); state.statusTimer = null; }
                updatePausedPreloadProgress(state);
                if (video.paused) activatePausedPreload();
                else if (video.readyState < 3) activatePausedPreload(true);
            } catch (error) {
                if (reader) { try { await reader.cancel(); } catch (ignoreReader) {} }
                if (writer) { try { await writer.abort(); } catch (ignoreWriter) {} }
                removePausedPreloadFile(state.fileName);
                if (state.generation === pausedPreloadGeneration && !destroyed && error &&
                        error.name !== "AbortError" && String(error.message || error) !== "Preload cancelled") {
                    state.started = false;
                    state.fileName = "";
                    renderCache();
                    /* Keep playback intact; the browser's native buffer remains available. */
                    if (window.console && console.warn) console.warn("Filed background video preload stopped:", error.message || error);
                }
            }
        }

        function schedulePausedPreload() {
            if (destroyed || video.ended || pausedPreloadTimer) return;
            var playing = !video.paused;
            if (playing && pausedPreload.started) return;
            pausedPreloadTimer = window.setTimeout(function () {
                pausedPreloadTimer = null;
                if (destroyed || video.ended) return;
                if (!video.paused) {
                    /* Playback gets first claim on the connection: wait until the
                       startup buffer is in before pulling the whole file. */
                    var remaining = duration > 0 ? Math.max(0, duration - globalTime()) : STARTUP_BUFFER_SECONDS;
                    var needed = Math.min(STARTUP_BUFFER_SECONDS, remaining);
                    if (pendingPlay || video.readyState < 3 || (bufferedAhead() < needed && video.readyState < 4)) {
                        schedulePausedPreload();
                        return;
                    }
                }
                if (pausedPreload.complete) { if (video.paused) activatePausedPreload(); }
                else if (!pausedPreload.started) startPausedPreload();
            }, playing ? 1200 : 180);
        }

        function chooseAutoQuality() {
            var connection = navigator.connection || navigator.mozConnection || navigator.webkitConnection || null;
            var downlink = connection ? Number(connection.downlink) : 0;
            var effectiveType = connection ? String(connection.effectiveType || "").toLowerCase() : "";
            var selected = "720p";
            if (effectiveType === "slow-2g" || effectiveType === "2g") selected = "240p";
            else if (downlink > 0) {
                /* Leave bitrate headroom so normal network variation does not
                   immediately consume the playback buffer. */
                if (downlink >= 4.5) selected = "720p";
                else if (downlink >= 2.4) selected = "480p";
                else if (downlink >= 1.4) selected = "360p";
                else selected = "240p";
            } else if (effectiveType === "3g") selected = "360p";
            else if (effectiveType === "4g") selected = "720p";
            if (autoQualityOverride) {
                var preferredIndex = AUTO_QUALITY_ORDER.indexOf(selected);
                var overrideIndex = AUTO_QUALITY_ORDER.indexOf(autoQualityOverride);
                if (overrideIndex >= 0 && preferredIndex >= 0 && overrideIndex < preferredIndex) selected = autoQualityOverride;
            }
            return selected;
        }

        function bufferedAhead() {
            var current = Number(video.currentTime) || 0;
            try {
                for (var i = 0; i < video.buffered.length; i++) {
                    if (current >= video.buffered.start(i) - 0.25 && current <= video.buffered.end(i) + 0.25) {
                        return Math.max(0, video.buffered.end(i) - current);
                    }
                }
            } catch (ignore) {}
            return 0;
        }

        function clearBufferWait() {
            if (bufferWaitTimer) window.clearTimeout(bufferWaitTimer);
            bufferWaitTimer = null;
        }

        function maybeStartPendingPlayback() {
            if (!pendingPlay || destroyed) return;
            var remaining = duration > 0 ? Math.max(0, duration - globalTime()) : STARTUP_BUFFER_SECONDS;
            var needed = Math.min(STARTUP_BUFFER_SECONDS, remaining);
            var ahead = bufferedAhead();
            if (ahead >= needed || video.readyState >= 4 || remaining <= 0.5) {
                pendingPlay = false;
                clearBufferWait();
                setChip("");
                tryPlay();
                return;
            }
            frame.classList.add("is-loading");
            setChip("Preloading video · " + Math.floor(ahead) + "/" + Math.ceil(needed) + "s", true);
            if (!bufferWaitTimer) bufferWaitTimer = window.setTimeout(function () {
                bufferWaitTimer = null;
                maybeStartPendingPlayback();
            }, 300);
        }

        function globalTime() { return Math.max(0, Math.min(duration || 1e9, offset + (Number(video.currentTime) || 0))); }
        function isFullscreen() { return document.fullscreenElement === root || document.webkitFullscreenElement === root; }

        function toast(message, actions, ms) {
            while (toastBox.firstChild) toastBox.removeChild(toastBox.firstChild);
            toastBox.appendChild(create("span", "filed-vtoast-text", message));
            if (actions) {
                for (var a = 0; a < actions.length; a++) {
                    (function (action) {
                        var b = create("button", "filed-vtoast-action", action.label); b.type = "button";
                        b.onclick = function (event) { event.stopPropagation(); toastBox.style.display = "none"; action.run(); };
                        toastBox.appendChild(b);
                    }(actions[a]));
                }
            }
            toastBox.style.display = "flex";
            if (toastTimer) window.clearTimeout(toastTimer);
            toastTimer = window.setTimeout(function () { toastBox.style.display = "none"; }, ms || (actions ? 7000 : 1400));
        }
        function setChip(message, keep) {
            if (chipTimer) window.clearTimeout(chipTimer);
            if (!message) { chip.style.display = "none"; return; }
            chip.textContent = message; chip.style.display = "block";
            if (!keep) chipTimer = window.setTimeout(function () { chip.style.display = "none"; }, 3500);
        }

        // ---------- layout / controls visibility ----------
        function updateAspect() {
            if (isChatPlayer && !isFullscreen()) {
                /* Chat embeds live in a fixed responsive 16:9 slot. Do not write
                   intrinsic video dimensions inline: that used to override the
                   embed's 270px cap and clip controls on portrait/4:3 videos. */
                frame.style.height = "";
                frame.style.maxHeight = "";
                return;
            }
            if (isFullscreen()) { frame.style.height = ""; frame.style.maxHeight = ""; return; }
            if (video.videoWidth > 0 && video.videoHeight > 0) {
                var width = root.clientWidth || frame.clientWidth || 640;
                var height = width * video.videoHeight / video.videoWidth;
                if (window.innerHeight) height = Math.min(height, window.innerHeight * 0.72);
                frame.style.height = Math.max(160, Math.round(height)) + "px";
                frame.style.maxHeight = "72vh";
            }
        }
        function showControls() {
            frame.classList.remove("is-idle");
            if (idleTimer) window.clearTimeout(idleTimer);
            if (!video.paused && !scrubbing && menu.style.display === "none") {
                idleTimer = window.setTimeout(function () { if (!video.paused && !scrubbing && menu.style.display === "none") frame.classList.add("is-idle"); }, 2600);
            }
        }
        function closeMenu() { menu.style.display = "none"; showControls(); }

        // ---------- timeline ----------
        function renderTimeline() {
            var position = scrubbing ? scrubTime : globalTime();
            if (!duration && isFinite(video.duration) && video.duration > 0 && activeQuality === "original") duration = video.duration;
            var percent = duration > 0 ? clamp(position / duration * 100, 0, 100) : 0;
            tlPlayed.style.width = percent + "%";
            tlThumb.style.left = percent + "%";
            var bufferedEnd = 0;
            try {
                for (var i = 0; i < video.buffered.length; i++) {
                    if (video.currentTime >= video.buffered.start(i) - 0.25 && video.currentTime <= video.buffered.end(i) + 0.25) bufferedEnd = offset + video.buffered.end(i);
                }
            } catch (ignore) {}
            var preloadState = pausedPreload;
            if (preloadState && preloadState.started && !preloadState.activated && preloadState.url &&
                    preloadState.generation === pausedPreloadGeneration) {
                var preloadEnd = (Number(preloadState.streamOffset) || 0) + (Number(preloadState.bufferedSeconds) || 0);
                if (preloadState.complete && duration > 0) preloadEnd = duration;
                bufferedEnd = Math.max(bufferedEnd, preloadEnd);
            }
            tlBuffer.style.width = (duration > 0 ? clamp(bufferedEnd / duration * 100, 0, 100) : 0) + "%";
            timeLabel.textContent = formatTime(position) + " / " + (duration > 0 ? formatTime(duration) : "--:--");
            timeline.setAttribute("aria-valuemin", "0"); timeline.setAttribute("aria-valuemax", String(Math.floor(duration || 0)));
            timeline.setAttribute("aria-valuenow", String(Math.floor(position))); timeline.setAttribute("aria-valuetext", formatTime(position));
        }
        function updatePlayState() {
            var paused = video.paused;
            setIcon(playButton, paused ? "play" : "pause");
            playButton.title = paused ? "Play (k)" : "Pause (k)";
            playButton.setAttribute("aria-label", paused ? "Play" : "Pause");
            frame.classList.toggle("is-paused", paused);
            setIcon(bigPlay, video.ended ? "replay" : "play");
            showControls();
        }
        function updateVolumeUi() {
            var silent = video.muted || video.volume === 0;
            setIcon(muteButton, silent ? "muted" : "volume");
            volume.value = String(video.muted ? 0 : video.volume);
        }
        function timeFromPointer(event) {
            var rect = timeline.getBoundingClientRect();
            var ratio = rect.width > 0 ? clamp((event.clientX - rect.left) / rect.width, 0, 1) : 0;
            return {time: ratio * (duration || 0), x: ratio * rect.width};
        }
        timeline.addEventListener("pointerdown", function (event) {
            if (!duration) return;
            scrubbing = true; frame.classList.add("is-scrubbing");
            try { timeline.setPointerCapture(event.pointerId); } catch (ignore) {}
            scrubTime = timeFromPointer(event).time; renderTimeline(); event.preventDefault();
        }, false);
        timeline.addEventListener("pointermove", function (event) {
            if (!duration) return;
            var info = timeFromPointer(event);
            tlTip.textContent = formatTime(info.time); tlTip.style.left = info.x + "px"; tlTip.style.display = "block";
            if (scrubbing) { scrubTime = info.time; renderTimeline(); }
        }, false);
        timeline.addEventListener("pointerleave", function () { if (!scrubbing) tlTip.style.display = "none"; }, false);
        function endScrub(event) {
            if (!scrubbing) return;
            scrubbing = false; frame.classList.remove("is-scrubbing"); tlTip.style.display = "none";
            if (event && event.type === "pointerup") scrubTime = timeFromPointer(event).time;
            seekTo(scrubTime); showControls();
        }
        timeline.addEventListener("pointerup", endScrub, false);
        timeline.addEventListener("pointercancel", endScrub, false);

        // ---------- transport ----------
        function tryPlay() {
            var promise;
            try { promise = video.play(); } catch (ignore) { return; }
            if (promise && promise.catch) {
                promise.catch(function (error) {
                    if (error && error.name === "NotAllowedError" && !video.muted) {
                        if (isChatPlayer) {
                            toast("The browser blocked playback with audio. Press Play again to start the video.", null, 5000);
                            updatePlayState();
                            return;
                        }
                        video.muted = true; updateVolumeUi();
                        var second; try { second = video.play(); } catch (ignoreTwo) { return; }
                        if (second && second.then) {
                            second.then(function () {
                                var actions = [{label: "Unmute", run: function () { video.muted = false; playerPrefs.muted = false; updateVolumeUi(); }}];
                                if (resumedFrom !== null) actions.push({label: "Start over", run: function () { seekTo(0); }});
                                toast((resumedFrom !== null ? "Resumed from " + formatTime(resumedFrom) + " · " : "") + "playing muted (the browser blocked sound)", actions, 8000);
                            }).catch(function () { updatePlayState(); });
                        }
                    }
                });
            }
        }
        function togglePlay() {
            cancelCountdown();
            if (video.ended) { playbackIntent = true; seekTo(0); tryPlay(); return; }
            if (video.paused) { playbackIntent = true; pendingPlay = false; clearBufferWait(); tryPlay(); }
            else { playbackIntent = false; video.pause(); }
        }
        function inSeekable(local) {
            try {
                for (var i = 0; i < video.seekable.length; i++) {
                    if (local >= video.seekable.start(i) - 0.05 && local <= video.seekable.end(i) - 0.5) return true;
                }
            } catch (ignore) {}
            return false;
        }
        function seekTo(target) {
            cancelCountdown();
            target = clamp(Number(target) || 0, 0, duration || Number(target) || 0);
            lastSeekAt = new Date().getTime();
            /* The whole video is already on this device: seek inside it instantly
               (including while playing) instead of going back to the network. */
            if (pausedPreload.complete && !pausedPreload.activated) {
                var localTarget = activeQuality === "original" ? target : target - offset;
                if (localTarget >= 0 && activatePausedPreload(true, localTarget)) { renderTimeline(); return; }
            }
            if (activeQuality === "original") { offset = 0; try { video.currentTime = target; } catch (ignore) {} renderTimeline(); return; }
            var local = target - offset;
            if (local >= 0 && inSeekable(local)) { try { video.currentTime = local; } catch (ignoreTwo) {} renderTimeline(); return; }
            startAt(target, autoQualityEnabled ? "auto" : activeQuality, !video.paused || video.ended);
        }
        function skip(delta) {
            seekTo(globalTime() + delta);
            toast((delta > 0 ? "+" : "−") + Math.abs(delta) + "s", null, 700);
        }
        function setVolume(value, silent) {
            value = clamp(value, 0, 1);
            video.volume = value; video.muted = value === 0;
            playerPrefs.volume = value > 0 ? value : playerPrefs.volume; playerPrefs.muted = value === 0; savePlayerPrefs(); updateVolumeUi();
            if (!silent) toast("Volume " + Math.round(value * 100) + "%", null, 700);
        }
        function toggleMute() {
            video.muted = !video.muted;
            if (!video.muted && video.volume === 0) video.volume = playerPrefs.volume > 0 ? playerPrefs.volume : 1;
            playerPrefs.muted = video.muted; savePlayerPrefs(); updateVolumeUi();
            toast(video.muted ? "Muted" : "Unmuted", null, 700);
        }
        function setSpeed(value) {
            value = clamp(value, 0.25, 4);
            playerPrefs.speed = value; savePlayerPrefs();
            video.defaultPlaybackRate = value; video.playbackRate = value;
            speedButton.textContent = value + "×"; speedSelect.value = String(value);
            toast(value + "× speed", null, 800);
        }
        function nextSpeedAbove(value) {
            for (var i = 0; i < SPEEDS.length; i++) { if (SPEEDS[i] > value + 0.001) return SPEEDS[i]; }
            return SPEEDS[SPEEDS.length - 1];
        }
        function stepSpeed(direction) {
            var index = 0, best = 99;
            for (var i = 0; i < SPEEDS.length; i++) { var d = Math.abs(SPEEDS[i] - playerPrefs.speed); if (d < best) { best = d; index = i; } }
            setSpeed(SPEEDS[clamp(index + direction, 0, SPEEDS.length - 1)]);
        }
        function applyFit() {
            if (FIT_MODES.every(function (mode) { return mode[0] !== playerPrefs.fit; })) playerPrefs.fit = "contain";
            root.setAttribute("data-fit", playerPrefs.fit);
            fitSelect.value = playerPrefs.fit;
        }
        function setFit(mode, announce) {
            playerPrefs.fit = mode; savePlayerPrefs(); applyFit();
            if (announce) {
                for (var i = 0; i < FIT_MODES.length; i++) if (FIT_MODES[i][0] === mode) toast("Fullscreen: " + FIT_MODES[i][1]);
            }
        }
        function cycleFit() {
            var index = 0;
            for (var i = 0; i < FIT_MODES.length; i++) if (FIT_MODES[i][0] === playerPrefs.fit) index = i;
            setFit(FIT_MODES[(index + 1) % FIT_MODES.length][0], true);
        }
        /* On phones, turn the screen to match the video (landscape video -> landscape). */
        function lockOrientationForVideo() {
            try {
                var coarse = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
                if (!coarse || !window.screen || !screen.orientation || !screen.orientation.lock) return;
                if (!(video.videoWidth > 0 && video.videoHeight > 0)) return;
                var wanted = video.videoWidth >= video.videoHeight ? "landscape" : "portrait";
                var pending = screen.orientation.lock(wanted);
                if (pending && pending.catch) pending.catch(function () {});
            } catch (ignore) {}
        }
        function unlockOrientation() {
            try { if (window.screen && screen.orientation && screen.orientation.unlock) screen.orientation.unlock(); } catch (ignore) {}
        }
        function toggleFullscreen() {
            try {
                if (isFullscreen()) { if (document.exitFullscreen) document.exitFullscreen(); else if (document.webkitExitFullscreen) document.webkitExitFullscreen(); }
                else if (root.requestFullscreen) { var entering = root.requestFullscreen({ navigationUI: "hide" }); if (entering && entering.catch) entering.catch(function () {}); }
                else if (root.webkitRequestFullscreen) root.webkitRequestFullscreen();
                else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
            } catch (ignore) {}
        }
        function togglePip() {
            try {
                if (document.pictureInPictureElement) document.exitPictureInPicture();
                else if (video.requestPictureInPicture) video.requestPictureInPicture();
            } catch (ignore) {}
        }
        function go(url) { if (url) { saveNow(); window.location.href = url; } }

        // ---------- up next ----------
        function cancelCountdown() {
            if (countdownTimer) window.clearInterval(countdownTimer);
            countdownTimer = null; upNext.style.display = "none";
        }
        function showUpNext() {
            var remaining = 6;
            while (upNext.firstChild) upNext.removeChild(upNext.firstChild);
            var label = create("div", "filed-vupnext-label", "Up next in " + remaining + "s");
            var name = create("div", "filed-vupnext-title", nextTitle || "Next video");
            var buttons = create("div", "filed-vupnext-buttons");
            var playNow = create("button", "filed-vupnext-button", "Play now"); playNow.type = "button";
            var cancel = create("button", "filed-vupnext-button", "Cancel"); cancel.type = "button";
            playNow.onclick = function (event) { event.stopPropagation(); go(nextUrl); };
            cancel.onclick = function (event) { event.stopPropagation(); cancelCountdown(); };
            buttons.appendChild(playNow); buttons.appendChild(cancel);
            upNext.appendChild(label); upNext.appendChild(name); upNext.appendChild(buttons);
            upNext.style.display = "block";
            countdownTimer = window.setInterval(function () {
                remaining--;
                if (remaining <= 0) { cancelCountdown(); go(nextUrl); return; }
                label.textContent = "Up next in " + remaining + "s";
            }, 1000);
        }

        // ---------- resume ----------
        function saveRemoteProgress(time, total, completed, force) {
            if (!progressUrl || !progressCsrf || typeof window.XMLHttpRequest !== "function") return;
            var now = new Date().getTime();
            if (!force && now - lastRemoteSave < 8000) return;
            lastRemoteSave = now;
            try {
                var request = new XMLHttpRequest();
                request.open("POST", progressUrl, true);
                request.setRequestHeader("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8");
                request.send("csrf=" + encodeURIComponent(progressCsrf) +
                    "&position=" + encodeURIComponent(Math.max(0, Number(time) || 0)) +
                    "&duration=" + encodeURIComponent(Math.max(0, Number(total) || 0)) +
                    "&completed=" + (completed ? "1" : "0"));
            } catch (ignore) {}
        }
        function loadRemoteProgress(callback) {
            if (!progressUrl || typeof window.XMLHttpRequest !== "function") {
                callback(loadResume(resumeKey));
                return;
            }
            try {
                var request = new XMLHttpRequest();
                request.open("GET", progressUrl, true);
                request.setRequestHeader("Accept", "application/json");
                request.onreadystatechange = function () {
                    if (request.readyState !== 4) return;
                    if (request.status >= 200 && request.status < 300) {
                        try {
                            var data = JSON.parse(request.responseText || "{}");
                            var saved = data && data.ok ? data.progress : null;
                            if (saved) {
                                if (!saved.completed && Number(saved.position) >= 5 &&
                                        (!saved.duration || Number(saved.position) < Number(saved.duration) - 10)) {
                                    callback({t: Number(saved.position), d: Number(saved.duration) || 0});
                                } else {
                                    callback(null);
                                }
                            } else {
                                /* Import an older device-local resume point the first time this
                                   episode is opened after its folder becomes a show. */
                                var local = loadResume(resumeKey);
                                if (local && local.t >= 5 && (!local.d || local.t < local.d - 10)) {
                                    callback(local);
                                    saveRemoteProgress(local.t, local.d || 0, false, true);
                                } else {
                                    callback(null);
                                }
                            }
                        } catch (ignoreParse) { callback(null); }
                    } else {
                        callback(loadResume(resumeKey));
                    }
                };
                request.send(null);
            } catch (ignore) { callback(loadResume(resumeKey)); }
        }
        function saveNow() {
            if (pendingSeek !== null || !duration || video.ended) return;
            var time = globalTime();
            if (time < 5) {
                storeResume(resumeKey, null);
                saveRemoteProgress(0, duration, false, false);
                return;
            }
            if (time > duration - 10) {
                storeResume(resumeKey, null);
                saveRemoteProgress(0, duration, true, false);
                return;
            }
            storeResume(resumeKey, time, duration);
            saveRemoteProgress(time, duration, false, false);
        }

        // ---------- screen wake lock + media keys ----------
        function acquireWake() {
            if (!navigator.wakeLock || wakeLock) return;
            try { navigator.wakeLock.request("screen").then(function (lock) { wakeLock = lock; lock.addEventListener("release", function () { wakeLock = null; }); }).catch(function () {}); } catch (ignore) {}
        }
        function releaseWake() { if (wakeLock) { try { wakeLock.release(); } catch (ignore) {} wakeLock = null; } }
        listen(document, "visibilitychange", function () {
            if (document.visibilityState === "visible" && !video.paused) acquireWake();
            if (document.visibilityState === "hidden") saveNow();
        });
        listen(window, "pagehide", function (event) {
            if (!event || !event.persisted) cancelPausedPreload();
        });
        /* Only the player that is actually playing may own the media keys.
           Claiming them at init time let the last-rendered (often detached)
           chat player answer a stray "play" from headset/keyboard media keys. */
        function claimMediaSession() {
            if (!("mediaSession" in navigator) || destroyed) return;
            try {
                navigator.mediaSession.metadata = new window.MediaMetadata({title: titleText, artist: "Filed"});
                navigator.mediaSession.setActionHandler("play", function () { if (destroyed) return; playbackIntent = true; tryPlay(); });
                navigator.mediaSession.setActionHandler("pause", function () { if (destroyed) return; playbackIntent = false; video.pause(); });
                navigator.mediaSession.setActionHandler("seekbackward", function () { if (!destroyed) skip(-10); });
                navigator.mediaSession.setActionHandler("seekforward", function () { if (!destroyed) skip(10); });
                navigator.mediaSession.setActionHandler("seekto", function (details) { if (!destroyed && details && details.seekTime !== undefined) seekTo(details.seekTime); });
                navigator.mediaSession.setActionHandler("nexttrack", nextUrl ? function () { go(nextUrl); } : null);
                navigator.mediaSession.setActionHandler("previoustrack", prevUrl ? function () { go(prevUrl); } : null);
            } catch (ignore) {}
        }

        /* Fully stop and release this player. Chat re-renders its whole
           transcript (for example right after you send a message); without this
           the removed <video> elements kept playing audio in the background and
           their document-level key handlers kept answering Space/K/M. */
        function destroy() {
            if (destroyed) return;
            destroyed = true;
            try { saveNow(); } catch (ignore) {}
            cancelPausedPreload();
            cancelPoll(); requestGeneration++;
            if (startUrl && activeQuality !== "original") {
                var cancelJoin = startUrl.indexOf("?") >= 0 ? "&" : "?";
                try { request(startUrl + cancelJoin + "quality=cancel&player=" + encodeURIComponent(playerId), function () {}); } catch (ignore) {}
            }
            if (resumeTimer) window.clearInterval(resumeTimer);
            if (countdownTimer) window.clearInterval(countdownTimer);
            if (idleTimer) window.clearTimeout(idleTimer);
            if (toastTimer) window.clearTimeout(toastTimer);
            if (chipTimer) window.clearTimeout(chipTimer);
            if (tapTimer) window.clearTimeout(tapTimer);
            clearBufferWait();
            resumeTimer = countdownTimer = idleTimer = toastTimer = chipTimer = tapTimer = null;
            releaseWake();
            for (var l = 0; l < documentListeners.length; l++) {
                try { documentListeners[l][0].removeEventListener(documentListeners[l][1], documentListeners[l][2], false); } catch (ignore) {}
            }
            documentListeners = [];
            try { video.pause(); } catch (ignore) {}
            try { video.removeAttribute("src"); video.load(); } catch (ignore) {}
            if (activePlayer === video) activePlayer = null;
            if (keyOwner === root) keyOwner = null;
            root.setAttribute("data-filed-player-ready", "destroyed");
            root._filedDestroy = null;
        }
        root._filedDestroy = destroy;
        watchForRemoval();

        // ---------- quality streaming ----------
        function request(url, done) {
            var x = new XMLHttpRequest(); x.open("GET", url, true);
            x.onreadystatechange = function () { if (x.readyState === 4) { var data = null; try { data = JSON.parse(x.responseText); } catch (ignore) {} done(x.status, data); } };
            x.onerror = function () { done(0, null); }; x.send(null);
        }
        function cancelPoll() { if (pollTimer && window.clearTimeout) window.clearTimeout(pollTimer); pollTimer = null; }
        function startAt(position, selectedQuality, playAfter, workerRetry) {
            if (!workerRetry) streamWorkerRetryUsed = false;
            position = Math.max(0, Math.min(duration || position, Number(position) || 0));
            cancelPausedPreload();
            clearBufferWait();
            var requestedQuality = selectedQuality || qualitySelect.value;
            autoQualityEnabled = requestedQuality === "auto";
            activeQuality = autoQualityEnabled ? chooseAutoQuality() : requestedQuality;
            qualitySelect.value = autoQualityEnabled ? "auto" : activeQuality;
            if (activeQuality === "original") {
                activeStreamStatusUrl = "";
                activeStreamOffset = 0;
                activeStreamDuration = duration || Number(video.duration) || 0;
                cancelPoll(); requestGeneration++;
                if (startUrl) {
                    var cancelSep = startUrl.indexOf("?") >= 0 ? "&" : "?";
                    request(startUrl + cancelSep + "quality=cancel&player=" + encodeURIComponent(playerId), function () {});
                }
                offset = 0; pendingPlay = playAfter !== false || playbackIntent; pendingSeek = position; video.src = original; video.load();
                setChip("Original quality"); renderTimeline(); return;
            }
            if (!startUrl) { toast("Quality streaming is unavailable here."); return; }
            cancelPoll();
            var generation = ++requestGeneration, playbackStarted = false;
            var fallbackReattached = false, fallbackResumeTime = null;
            setChip("Starting " + activeQuality + " stream at " + formatTime(position) + "…", true);
            frame.classList.add("is-loading");
            var separator = startUrl.indexOf("?") >= 0 ? "&" : "?";
            var url = startUrl + separator + "quality=" + encodeURIComponent(activeQuality) + "&seek=" + encodeURIComponent(position.toFixed(3)) + "&player=" + encodeURIComponent(playerId);
            request(url, function (code, data) {
                if (generation !== requestGeneration) return;
                if (code !== 200 || !data || !data.ok) {
                    frame.classList.remove("is-loading");
                    if (autoQualityEnabled) {
                        autoQualityEnabled = false;
                        activeStreamStatusUrl = "";
                        if (!video.paused) video.pause();
                        setChip("Auto transcoding unavailable");
                        toast((data && data.error) ? data.error : "Auto transcoding could not start. Original quality was not substituted.", null, 7000);
                        return;
                    }
                    setChip(""); toast(data && data.error ? data.error : "Unable to start stream.", null, 5000); return;
                }
                if (Number(data.duration) > 0) { duration = Number(data.duration); renderTimeline(); }
                activeStreamStatusUrl = data.status_url || "";
                activeStreamOffset = Math.max(0, Number(data.offset || position) || 0);
                activeStreamDuration = Math.max(0, (Number(data.duration) || duration || 0) - activeStreamOffset);
                function poll() {
                    request(data.status_url, function (statusCode, state) {
                        if (generation !== requestGeneration) return;
                        if (statusCode !== 200 || !state || !state.ok) { setChip("Unable to check stream status.", true); return; }
                        if (state.worker_fallback && !fallbackReattached) {
                            fallbackReattached = true;
                            if (playbackStarted) {
                                fallbackResumeTime = Math.max(0, Number(video.currentTime) || 0);
                                try { video.pause(); video.removeAttribute("src"); video.load(); } catch (ignoreFallbackReset) {}
                                playbackStarted = false;
                                pendingSeek = fallbackResumeTime;
                                pendingPlay = playAfter !== false || playbackIntent;
                            }
                        }
                        if ((state.streamable || state.status === "ready") && !playbackStarted) {
                            playbackStarted = true; offset = Number(data.offset || position); pendingPlay = playAfter !== false || playbackIntent; if (fallbackResumeTime === null) pendingSeek = null; video.src = data.media_url; video.load();
                        }
                        if (state.status === "error") { frame.classList.remove("is-loading"); setChip(""); toast(state.error || "Transcoding failed.", null, 5000); }
                        else if (state.status !== "ready") {
                            /* Keep transcoding/prebuffer progress internal. The player spinner
                               already communicates that playback is starting; do not expose
                               noisy per-percent or per-second status text over the video. */
                            pollTimer = window.setTimeout(poll, 800);
                        }
                    });
                }
                poll();
            });
        }

        // ---------- video events ----------
        function onMeta() {
            if (isFinite(video.duration) && video.duration > 0 && !duration && activeQuality === "original") duration = video.duration;
            updateAspect();
            if (pendingSeek !== null) { try { video.currentTime = pendingSeek; } catch (ignore) {} pendingSeek = null; }
            maybeStartPendingPlayback();
            renderTimeline();
            schedulePausedPreload();
        }
        video.addEventListener("loadedmetadata", onMeta, false);
        video.addEventListener("timeupdate", renderTimeline, false);
        video.addEventListener("progress", function () { renderTimeline(); maybeStartPendingPlayback(); }, false);
        video.addEventListener("canplay", maybeStartPendingPlayback, false);
        video.addEventListener("canplaythrough", maybeStartPendingPlayback, false);
        video.addEventListener("durationchange", renderTimeline, false);
        video.addEventListener("play", function () {
            if (destroyed) { try { video.pause(); } catch (ignore) {} return; }
            cancelCountdown(); updatePlayState(); acquireWake(); claimMediaSession();
            if (activePlayer && activePlayer !== video) { try { activePlayer.pause(); } catch (ignore) {} }
            activePlayer = video; keyOwner = root;
        }, false);
        video.addEventListener("pause", function () {
            updatePlayState(); releaseWake(); saveNow();
            schedulePausedPreload();
        }, false);
        video.addEventListener("ended", function () {
            updatePlayState(); releaseWake(); storeResume(resumeKey, null);
            saveRemoteProgress(0, duration || video.duration || 0, true, true);
            frame.classList.remove("is-idle");
            if (nextUrl && playerPrefs.autonext) showUpNext();
        }, false);
        video.addEventListener("volumechange", updateVolumeUi, false);
        video.addEventListener("waiting", function () {
            frame.classList.add("is-loading");
            /* Starved while the full copy is already local: switch to it now. */
            if (!video.paused && !video.seeking && pausedPreload.complete && !pausedPreload.activated) activatePausedPreload(true);
            if (!video.paused && !video.seeking && new Date().getTime() - lastSeekAt > 2000) stallStart = new Date().getTime();
        }, false);
        video.addEventListener("seeking", function () { frame.classList.add("is-loading"); lastSeekAt = new Date().getTime(); }, false);
        function playingAgain() {
            frame.classList.remove("is-loading");
            if (stallStart) {
                var now = new Date().getTime();
                if (now - stallStart >= 1200) {
                    stalls.push(now);
                    stalls = stalls.filter(function (t) { return now - t < 45000; });
                    if (stalls.length >= 3 && startUrl && !autoDowngraded) {
                        if (autoQualityEnabled) {
                            var qualityIndex = AUTO_QUALITY_ORDER.indexOf(activeQuality);
                            if (qualityIndex > 0) {
                                autoDowngraded = true;
                                autoQualityOverride = AUTO_QUALITY_ORDER[qualityIndex - 1];
                                toast("Connection is buffering — Auto switched to " + autoQualityOverride, null, 5000);
                                startAt(globalTime(), "auto", true);
                            }
                        } else if (activeQuality === "original") {
                            autoDowngraded = true;
                            toast("Buffering a lot — switched to 720p", [{label: "Back to Original", run: function () { startAt(globalTime(), "original", true); }}], 9000);
                            startAt(globalTime(), "720p", true);
                        }
                    }
                }
                stallStart = 0;
            }
        }
        video.addEventListener("playing", playingAgain, false);
        video.addEventListener("playing", schedulePausedPreload, false);
        video.addEventListener("canplay", function () { frame.classList.remove("is-loading"); }, false);
        video.addEventListener("error", function () {
            var code = video.error ? video.error.code : 0;
            pendingPlay = false;
            clearBufferWait();
            frame.classList.remove("is-loading");
            if (activeQuality !== "original" && startUrl && activeStreamStatusUrl && !streamWorkerRetryUsed) {
                streamWorkerRetryUsed = true;
                var retryQuality = autoQualityEnabled ? "auto" : activeQuality;
                toast("Reconnecting the video stream…", null, 3500);
                startAt(globalTime(), retryQuality, playbackIntent, true);
                return;
            }
            if (activeQuality === "original" && startUrl && !fallbackTried && (code === 3 || code === 4)) {
                fallbackTried = true;
                var from = pendingSeek !== null ? pendingSeek : globalTime();
                var fallbackQuality = sourceMime === "video/mp4" ? "webm" : "1080p";
                toast("Your browser can't play the original file — switching to a streamed " + fallbackQuality + " copy…", null, 5000);
                startAt(from, fallbackQuality, playbackIntent);
                return;
            }
            toast(startUrl ? "Playback error. Try another quality in Settings." : "Playback error. Try downloading the file.", null, 5000);
        }, false);

        // ---------- pointer interaction ----------
        frame.addEventListener("pointerdown", function (event) { lastPointerType = event.pointerType || "mouse"; keyOwner = root; }, false);
        frame.addEventListener("focusin", function () { keyOwner = root; }, false);
        frame.addEventListener("pointermove", function () { showControls(); }, false);
        frame.addEventListener("pointerleave", function () { if (!video.paused && !scrubbing && menu.style.display === "none") frame.classList.add("is-idle"); }, false);
        frame.addEventListener("click", function (event) {
            if (inside(event.target, "filed-vbar", frame) || inside(event.target, "filed-vmenu", frame) || inside(event.target, "filed-vupnext", frame) || inside(event.target, "filed-vtoast", frame)) return;
            if (menu.style.display !== "none") { closeMenu(); return; }
            if (lastPointerType === "touch") {
                var now = new Date().getTime();
                if (lastTap && now - lastTap.t < 320 && Math.abs(event.clientX - lastTap.x) < 70) {
                    if (tapTimer) window.clearTimeout(tapTimer);
                    lastTap = null;
                    var rect = frame.getBoundingClientRect(), ratio = (event.clientX - rect.left) / (rect.width || 1);
                    if (ratio < 0.33) skip(-10); else if (ratio > 0.66) skip(10); else toggleFullscreen();
                    return;
                }
                lastTap = {t: now, x: event.clientX};
                tapTimer = window.setTimeout(function () {
                    lastTap = null;
                    if (video.paused) togglePlay();
                    else if (frame.classList.contains("is-idle")) showControls();
                    else togglePlay();
                }, 320);
                return;
            }
            togglePlay();
        }, false);
        frame.addEventListener("dblclick", function (event) {
            if (lastPointerType === "touch") return;
            if (inside(event.target, "filed-vbar", frame) || inside(event.target, "filed-vmenu", frame) || inside(event.target, "filed-vupnext", frame)) return;
            toggleFullscreen();
        }, false);
        bigPlay.addEventListener("click", function (event) { event.stopPropagation(); togglePlay(); }, false);

        playButton.onclick = togglePlay;
        prevButton.onclick = function () { go(prevUrl); };
        nextButton.onclick = function () { go(nextUrl); };
        muteButton.onclick = toggleMute;
        volume.oninput = function () { setVolume(Number(volume.value), true); };
        speedButton.onclick = function () { setSpeed(playerPrefs.speed >= SPEEDS[SPEEDS.length - 1] ? SPEEDS[0] : nextSpeedAbove(playerPrefs.speed)); };
        pipButton.onclick = togglePip;
        fullButton.onclick = toggleFullscreen;
        settingsButton.onclick = function (event) {
            event.stopPropagation();
            menu.style.display = menu.style.display === "none" ? "block" : "none";
            showControls();
        };
        qualitySelect.onchange = function () {
            autoQualityOverride = "";
            autoDowngraded = false;
            startAt(globalTime(), qualitySelect.value, !video.paused);
        };
        speedSelect.onchange = function () { setSpeed(Number(speedSelect.value)); };
        autoplayBox.onchange = function () { playerPrefs.autoplay = autoplayBox.checked; savePlayerPrefs(); };
        autonextBox.onchange = function () { playerPrefs.autonext = autonextBox.checked; savePlayerPrefs(); if (!playerPrefs.autonext) cancelCountdown(); };
        function onFullscreenChange() {
            setIcon(fullButton, isFullscreen() ? "exitfs" : "fullscreen");
            if (isFullscreen()) lockOrientationForVideo(); else unlockOrientation();
            updateAspect(); showControls();
        }
        fitSelect.onchange = function () { setFit(fitSelect.value, false); };
        applyFit();
        listen(document, "fullscreenchange", onFullscreenChange);
        listen(document, "webkitfullscreenchange", onFullscreenChange);
        if (window.addEventListener) {
            listen(window, "resize", updateAspect);
            listen(window, "pagehide", saveNow);
        }

        // ---------- keyboard ----------
        listen(document, "keydown", function (event) {
            if (destroyed) return;
            /* With several chat videos on screen only the one you last
               clicked/played reacts to Space, K, M and friends — they used to
               all toggle at once. A standalone player owns the keys by default. */
            if (isChatPlayer && keyOwner !== root) return;
            if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
            var target = event.target, tag = target && target.tagName ? target.tagName : "";
            if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (target && target.isContentEditable)) return;
            if (target && target.getAttribute && target.getAttribute("role") === "slider" && target !== timeline) return;
            var key = event.key, handled = true;
            if (key === " " || key === "Spacebar") { if (tag === "BUTTON") return; togglePlay(); }
            else if (key === "k" || key === "K") togglePlay();
            else if (key === "ArrowLeft") skip(-5);
            else if (key === "ArrowRight") skip(5);
            else if (key === "j" || key === "J") skip(-10);
            else if (key === "l" || key === "L") skip(10);
            else if (key === "ArrowUp") setVolume((video.muted ? 0 : video.volume) + 0.05);
            else if (key === "ArrowDown") setVolume((video.muted ? 0 : video.volume) - 0.05);
            else if (key === "m" || key === "M") toggleMute();
            else if (key === "f" || key === "F") toggleFullscreen();
            else if (key === "z" || key === "Z") cycleFit();
            else if (key === "i" || key === "I") togglePip();
            else if (key === "<") stepSpeed(-1);
            else if (key === ">") stepSpeed(1);
            else if (key === "n" || key === "N") { if (nextUrl) go(nextUrl); else handled = false; }
            else if (key === "p" || key === "P") { if (prevUrl) go(prevUrl); else handled = false; }
            else if (key === "Home") seekTo(0);
            else if (key === "End") seekTo(Math.max(0, (duration || 0) - 1));
            else if (key === "," && video.paused) { seekTo(globalTime() - 1 / 30); }
            else if (key === "." && video.paused) { seekTo(globalTime() + 1 / 30); }
            else if (key.length === 1 && key >= "0" && key <= "9" && duration) seekTo(duration * Number(key) / 10);
            else if (key === "Escape" && menu.style.display !== "none") closeMenu();
            else handled = false;
            if (handled) { event.preventDefault(); showControls(); }
        });

        // ---------- start ----------
        speedButton.textContent = playerPrefs.speed + "×"; speedSelect.value = String(playerPrefs.speed);
        function startPlayer(saved) {
        if (sourceUnsupported && startUrl) {
                var startupQuality = sourceMime === "video/mp4" ? "webm" : "1080p";
                var resumePosition = saved && saved.t >= 5 && (!saved.d || saved.t < saved.d - 10) ? saved.t : 0;
                setChip("This browser cannot play " + sourceMime + " — preparing a compatible copy…", true);
                playbackIntent = autoplayEnabled;
                qualitySelect.value = startupQuality;
                startAt(resumePosition, startupQuality, autoplayEnabled);
            } else {
                var resumePosition = saved && saved.t >= 5 && (!saved.d || saved.t < saved.d - 10) ? saved.t : 0;
                if (saved && saved.t >= 5 && (!saved.d || saved.t < saved.d - 10)) {
                    resumedFrom = saved.t;
                    if (video.readyState >= 1) {
                        try { video.currentTime = saved.t; } catch (ignoreResumeSeek) { pendingSeek = saved.t; }
                    } else {
                        pendingSeek = saved.t;
                    }
                    toast("Resumed from " + formatTime(saved.t), [{label: "Start over", run: function () {
                        seekTo(0); storeResume(resumeKey, null); saveRemoteProgress(0, saved.d || duration, false, true);
                    }}], 6000);
                }
                if (startUrl && qualitySelect.value === "auto") {
                    playbackIntent = autoplayEnabled;
                    startAt(resumePosition, "auto", autoplayEnabled);
                } else if (autoplayEnabled) {
                    playbackIntent = true;
                    pendingPlay = true;
                }
            }
        }
        if (progressUrl) loadRemoteProgress(startPlayer);
        else startPlayer(loadResume(resumeKey));
        resumeTimer = window.setInterval(function () {
            if (!root.isConnected && root.isConnected !== undefined) { destroy(); return; }
            if (!video.paused) saveNow();
        }, 5000);
        if (video.readyState >= 1) onMeta();
        updateVolumeUi(); updatePlayState(); renderTimeline();
        if (!video.readyState || sourceUnsupported) frame.classList.add("is-loading");
    }
    window.FiledInitVideoPlayer = init;
    window.FiledDestroyVideoPlayer = destroyPlayer;
    var players = document.getElementsByClassName ? document.getElementsByClassName("filed-video-player") : [];
    for (var n = 0; n < players.length; n++) init(players[n]);
}());

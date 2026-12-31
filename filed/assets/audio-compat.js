/* Filed audio compatibility: retry failed native playback through JavaScript Audio. */
(function (window, document) {
    "use strict";
    var activePlayer = null;

    function addEvent(node, name, callback) {
        if (node.addEventListener) node.addEventListener(name, callback, false);
        else if (node.attachEvent) node.attachEvent("on" + name, callback);
    }

    function audioSource(node) {
        var sourceNodes, i, value;
        if (node.currentSrc) return node.currentSrc;
        if (node.src) return node.src;
        sourceNodes = node.getElementsByTagName("source");
        for (i = 0; i < sourceNodes.length; i++) {
            value = sourceNodes[i].src || sourceNodes[i].getAttribute("src");
            if (value) return value;
        }
        return "";
    }

    function createPlayer(nativeAudio) {
        if (typeof window.Audio !== "function") return null;
        var player, stream = nativeAudio.srcObject || nativeAudio.mozSrcObject || nativeAudio.webkitSrcObject;
        try {
            player = new window.Audio();
            if (stream) {
                if ("srcObject" in player) player.srcObject = stream;
                else if ("mozSrcObject" in player) player.mozSrcObject = stream;
                else if (window.URL && window.URL.createObjectURL) player.src = window.URL.createObjectURL(stream);
                else return null;
            } else {
                var source = audioSource(nativeAudio);
                if (!source) return null;
                player.src = source;
            }
            player.preload = "none";
            player.volume = typeof nativeAudio.volume === "number" ? nativeAudio.volume : 1;
            player.loop = !!nativeAudio.loop;
            if (typeof nativeAudio.playbackRate === "number") player.playbackRate = nativeAudio.playbackRate;
            return player;
        } catch (error) {
            return null;
        }
    }

    function attach(nativeAudio) {
        if (!nativeAudio || !nativeAudio.nodeName || nativeAudio.nodeName.toLowerCase() !== "audio") return null;
        if (nativeAudio.getAttribute("data-filed-audio-managed") === "1") return null;
        if (nativeAudio.getAttribute("data-filed-audio-compat") === "1") return nativeAudio._filedAudioCompat || null;
        nativeAudio.setAttribute("data-filed-audio-compat", "1");

        var status = document.createElement("span");
        status.className = "filed-audio-js-status";
        status.setAttribute("role", "status");
        status.setAttribute("aria-live", "polite");
        var parent = nativeAudio.parentNode;
        if (parent) {
            if (nativeAudio.nextSibling) parent.insertBefore(status, nativeAudio.nextSibling);
            else parent.appendChild(status);
        }
        nativeAudio._filedAudioFallbackStatus = status;

        var fallbackPlayer = null;
        var nativePlayRequested = false;
        var fallbackActive = false;

        function setStatus(message) {
            if (status) status.textContent = message || "";
        }
        function clearActive() {
            if (activePlayer === fallbackPlayer) activePlayer = null;
            fallbackActive = false;
        }
        function getPlayer() {
            if (!fallbackPlayer) {
                fallbackPlayer = createPlayer(nativeAudio);
                if (!fallbackPlayer) {
                    setStatus("This browser cannot start the alternate audio player.");
                    return null;
                }
                addEvent(fallbackPlayer, "play", function () {
                    fallbackActive = true;
                    setStatus("Using alternate audio playback.");
                });
                addEvent(fallbackPlayer, "ended", function () {
                    setStatus("");
                    clearActive();
                });
                addEvent(fallbackPlayer, "error", function () {
                    setStatus("Alternate playback could not load this sound. Try downloading the file.");
                    clearActive();
                });
                addEvent(fallbackPlayer, "pause", function () {
                    if (!fallbackPlayer.ended && fallbackActive) setStatus("Alternate audio playback paused.");
                });
            }
            return fallbackPlayer;
        }
        function startFallback() {
            var player = getPlayer();
            if (!player) return false;
            if (activePlayer && activePlayer !== player) {
                try { activePlayer.pause(); } catch (ignorePrevious) {}
            }
            if (!player.paused) return true;
            try {
                if (player.ended) player.currentTime = 0;
                if (nativeAudio.currentTime > 0 && isFinite(nativeAudio.currentTime)) {
                    try { player.currentTime = nativeAudio.currentTime; } catch (ignoreSeek) {}
                }
                activePlayer = player;
                setStatus("Normal playback failed. Trying alternate audio playback...");
                var result = player.play();
                if (result && result.catch) result.catch(function () {
                    setStatus("The browser blocked alternate playback. Try pressing the normal Play control again.");
                    clearActive();
                });
                return true;
            } catch (error) {
                setStatus("Alternate playback failed. Try downloading the file.");
                clearActive();
                return false;
            }
        }

        addEvent(nativeAudio, "play", function () {
            nativePlayRequested = true;
            if (nativeAudio.error) startFallback();
        });
        addEvent(nativeAudio, "error", function () {
            if (nativePlayRequested) startFallback();
            else setStatus("Built-in audio is unavailable. Press Play to try the alternate player.");
        });
        addEvent(nativeAudio, "stalled", function () {
            if (nativePlayRequested && nativeAudio.error) startFallback();
        });
        addEvent(nativeAudio, "playing", function () {
            if (!fallbackActive) setStatus("");
        });
        addEvent(nativeAudio, "pause", function () {
            if (!fallbackActive) nativePlayRequested = false;
        });
        addEvent(nativeAudio, "ended", function () { nativePlayRequested = false; });

        var api = {
            status: status,
            fail: function (message) { setStatus(message || "Built-in audio failed. Trying alternate playback..."); startFallback(); },
            retry: startFallback
        };
        nativeAudio._filedAudioCompat = api;
        return api;
    }

    function scan(root) {
        if (!root) return;
        if (root.nodeName && root.nodeName.toLowerCase() === "audio") attach(root);
        if (!root.getElementsByTagName) return;
        var nodes = root.getElementsByTagName("audio"), i;
        for (i = 0; i < nodes.length; i++) attach(nodes[i]);
    }

    function reportFailure(nativeAudio, message) {
        if (!nativeAudio) return;
        var info = nativeAudio._filedAudioCompat || attach(nativeAudio);
        if (info) info.fail(message);
    }

    window.FILED_AUDIO = {
        attach: attach,
        scan: scan,
        reportFailure: reportFailure,
        play: function (url, volume) {
            if (typeof window.Audio !== "function") return null;
            var player = new window.Audio(url);
            if (typeof volume === "number") player.volume = volume;
            return player;
        }
    };

    if (document.addEventListener) {
        document.addEventListener("DOMContentLoaded", function () { scan(document); }, false);
    } else {
        window.setTimeout(function () { scan(document); }, 0);
    }
    if (window.MutationObserver && document.documentElement) {
        try {
            var observer = new window.MutationObserver(function (records) {
                var i, j, added;
                for (i = 0; i < records.length; i++) {
                    for (j = 0; j < records[i].addedNodes.length; j++) {
                        added = records[i].addedNodes[j];
                        if (added.nodeType === 1) scan(added);
                    }
                }
            });
            observer.observe(document.documentElement, {childList: true, subtree: true});
        } catch (ignoreObserver) {}
    }
}(window, document));

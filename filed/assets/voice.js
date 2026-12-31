(function () {
    "use strict";
    var app = document.getElementById("filed-vc");
    if (!app) return;

    var csrf = app.getAttribute("data-csrf") || "";
    var initialRoomPath = app.getAttribute("data-room-path") || "chat/vc";
    var roomPath = initialRoomPath;
    var resumeRoom = "";
    var persistentDock = app.getAttribute("data-persistent-dock") === "1";
    var persistentDockActive = false;
    var dockPromoted = false;
    var dockResizeObserver = null;
    function syncDockSpace() {
        if (!document.documentElement) return;
        if (!persistentDockActive || !document.body) {
            document.documentElement.style.removeProperty("--vc-dock-space");
            return;
        }
        var dockHeight = Math.ceil(app.getBoundingClientRect().height || 0);
        document.documentElement.style.setProperty("--vc-dock-space", dockHeight + "px");
    }
    if (window.ResizeObserver) {
        dockResizeObserver = new ResizeObserver(syncDockSpace);
        dockResizeObserver.observe(app);
    }
    window.addEventListener("resize", syncDockSpace);
    function promoteVoiceDock() {
        if (!document.body) return;
        if (app.parentNode !== document.body) document.body.appendChild(app);
        dockPromoted = true;
        if ((" " + app.className + " ").indexOf(" vc-persistent-dock-active ") < 0) app.className += " vc-persistent-dock-active";
        if ((" " + document.body.className + " ").indexOf(" vc-dock-open ") < 0) document.body.className += " vc-dock-open";
        persistentDockActive = true;
        syncDockSpace();
    }
    window.__filedPromoteVoiceDock = promoteVoiceDock;
    // Keep the navigation dock outside page-specific containers so transforms,
    // overflow rules, and narrow layouts cannot clip the full-width bottom bar.
    if (persistentDock && document.body && app.parentNode !== document.body) {
        document.body.appendChild(app);
    }
    var resumeStorageKey = "filed-vc-active-room";
    try {
        resumeRoom = window.sessionStorage.getItem(resumeStorageKey) || "";
    } catch (ignoreSessionStorage) {}
    // The value is only a hint from this browser tab. Every room API still
    // validates the path against a real Filed VC folder on the server.
    if (resumeRoom && resumeRoom.charAt(0) !== "/" && resumeRoom.split("/").every(function (part) {
        return part && part !== "." && part !== "..";
    })) {
        roomPath = resumeRoom;
        if (persistentDock || roomPath !== initialRoomPath) {
            if ((" " + app.className + " ").indexOf(" vc-persistent-dock-active ") < 0) {
                app.className += " vc-persistent-dock-active";
            }
            persistentDockActive = true;
            if (document.body && (" " + document.body.className + " ").indexOf(" vc-dock-open ") < 0) {
                document.body.className += " vc-dock-open";
            }
            syncDockSpace();
            var pathLabel = app.querySelector ? app.querySelector(".chat-document-path") : null;
            if (pathLabel) pathLabel.textContent = "/" + roomPath;
        }
    } else {
        resumeRoom = "";
        try { window.sessionStorage.removeItem(resumeStorageKey); } catch (ignoreClearStorage) {}
    }
    function withRoom(url) {
        return url + (url.indexOf("?") >= 0 ? "&" : "?") + "room=" + encodeURIComponent(roomPath);
    }
    var selfId = String(app.getAttribute("data-user-id") || "");
    var selfName = app.getAttribute("data-user-name") || "You";
    var pcMap = {};
    var localStream = null;
    var screenStream = null;
    var selectedInputDeviceId = "";
    var selectedOutputDeviceId = "";
    var microphoneSwitchInFlight = false;
    var inputPreferenceKey = "filed-vc-input-device";
    var outputPreferenceKey = "filed-vc-output-device";
    try {
        selectedInputDeviceId = window.localStorage.getItem(inputPreferenceKey) || "";
        selectedOutputDeviceId = window.localStorage.getItem(outputPreferenceKey) || "";
    } catch (ignoreDevicePreferences) {}
    var recorder = null;
    var recordingId = "";
    var recordingQueue = [];
    var sendingChunk = false;
    var recordingStopping = false;
    var joined = false;
    var joinedAt = 0;
    var diagnosticSessionId = "";
    var diagnosticTimer = null;
    var diagnosticRefreshInFlight = false;
    var diagnosticLastSampleAt = 0;
    window.__filedVoiceIsJoined = function () { return joined; };
    var stateTimer = null;
    var signalTimer = null;
    var signalPollInFlight = false;
    var statePollInFlight = false;
    var signalPollFailures = 0;
    var statePollFailures = 0;
    var signalQueue = Promise.resolve();
    var signalOutQueues = {};
    var signalClientCounter = 0;
    var joinInProgress = false;
    var micRecoveryInFlight = false;
    var localMuted = false;
    var voiceGeneration = 0;
    var peerLastSignal = {};
    var peerRebuilds = {};
    var signalFailures = {};
    var lastOnline = [];
    var reassertInFlight = false;
    var exiting = false;
    var blockedAudio = [];
    var RTCPeer = window.RTCPeerConnection || window.webkitRTCPeerConnection;
    var iceServers = [
        {urls: "stun:stun.l.google.com:19302"},
        {urls: "stun:stun1.l.google.com:19302"},
        {urls: "stun:stun.cloudflare.com:3478"}
    ];
    try {
        var configuredIce = JSON.parse(app.getAttribute("data-ice-servers") || "[]");
        if (Array.isArray(configuredIce)) iceServers = iceServers.concat(configuredIce);
    } catch (ignoreIceConfig) {}
    var hasTurn = iceServers.some(function (server) {
        var urls = Array.isArray(server.urls) ? server.urls : [server.urls];
        return urls.some(function (url) { return typeof url === "string" && /^turns?:/i.test(url); });
    });
    function newTag() {
        return Math.random().toString(36).slice(2, 10) + Date.now().toString(36).slice(-4);
    }

    function id(name) { return document.getElementById(name); }
    function node(tag, cls, value) {
        var result = document.createElement(tag);
        if (cls) result.className = cls;
        if (value !== undefined) result.appendChild(document.createTextNode(String(value)));
        return result;
    }
    function encode(values) {
        var parts = [], key;
        for (key in values) if (Object.prototype.hasOwnProperty.call(values, key)) {
            parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(values[key]));
        }
        return parts.join("&");
    }
    function request(method, url, body, done, raw) {
        var x = new XMLHttpRequest();
        var completed = false;
        function finish(code, data) {
            if (completed) return;
            completed = true;
            if (done) done(code, data);
        }
        if (url.indexOf("/vc/") === 0) url = withRoom(url);
        try {
            x.open(method, url, true);
            x.timeout = 15000;
            x.ontimeout = function () { finish(0, null); };
            if (method === "POST") {
                x.setRequestHeader("X-Filed-CSRF", csrf);
                if (!raw) x.setRequestHeader("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8");
                else x.setRequestHeader("Content-Type", "application/octet-stream");
            }
            x.onreadystatechange = function () {
                if (x.readyState === 4) {
                    var data = null;
                    try { data = JSON.parse(x.responseText); } catch (ignore) {}
                    finish(x.status, data);
                }
            };
            x.onerror = function () { finish(0, null); };
            x.send(body || null);
        } catch (error) {
            finish(0, null);
        }
        return x;
    }
    function requestAsync(method, url, body) {
        return new Promise(function (resolve) {
            request(method, url, body, function (code, data) { resolve({code: code, data: data}); });
        });
    }
    function waitFor(ms) {
        return new Promise(function (resolve) { window.setTimeout(resolve, ms); });
    }
    function newSignalClientId() {
        signalClientCounter = (signalClientCounter + 1) % 1000000000;
        return Date.now().toString(36) + "_" + signalClientCounter.toString(36) + "_" + Math.random().toString(36).slice(2, 12);
    }
    function postAction(action, done) {
        request("POST", "/vc/api/action", encode({csrf: csrf, action: action}), done);
    }
    function status(message) {
        id("vc-status").textContent = message;
        if (!dockResizeObserver) syncDockSpace();
    }
    function note(message) {
        var node = id("vc-note");
        if (node) node.textContent = message || "";
        if (!dockResizeObserver) syncDockSpace();
    }


    // Voice diagnostics are persisted to the user's account-scoped Diagnostics page.
    // Only aggregate WebRTC metrics are uploaded; SDP and candidate addresses stay local.
    function formatCallDuration(milliseconds) {
        if (!milliseconds || milliseconds < 0) return "—";
        var total = Math.floor(milliseconds / 1000);
        var hours = Math.floor(total / 3600);
        var minutes = Math.floor((total % 3600) / 60);
        var seconds = total % 60;
        return (hours ? String(hours).padStart(2, "0") + ":" : "") +
            String(minutes).padStart(2, "0") + ":" + String(seconds).padStart(2, "0");
    }

    function formatRate(value) {
        if (value === null || value === undefined || !isFinite(value)) return "—";
        if (value >= 1000) return (value / 1000).toFixed(1) + " Mbps";
        return Math.round(value) + " kbps";
    }

    function recordDiagnosticEvent(kind, detail, metrics) {
        if (!diagnosticSessionId) return;
        var payload = {
            session_id: diagnosticSessionId,
            kind: String(kind || "Event").slice(0, 48),
            detail: String(detail || "").slice(0, 240),
            metrics: metrics && typeof metrics === "object" ? metrics : {}
        };
        request("POST", "/vc/api/diagnostics", encode({csrf: csrf, event: JSON.stringify(payload)}), function () {});
    }

    function currentNetworkDescription() {
        var parts = [navigator.onLine === false ? "Offline" : "Online"];
        var connection = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
        if (connection) {
            if (connection.type) parts.push(String(connection.type));
            else if (connection.effectiveType) parts.push(String(connection.effectiveType));
            if (typeof connection.downlink === "number" && isFinite(connection.downlink)) {
                parts.push(connection.downlink.toFixed(1) + " Mbps downlink estimate");
            }
            if (typeof connection.rtt === "number" && isFinite(connection.rtt)) {
                parts.push("network RTT " + Math.round(connection.rtt) + " ms");
            }
        }
        return parts.join(" · ");
    }

    function localMicrophoneDescription() {
        if (!localStream) return "Not active";
        var tracks = localStream.getAudioTracks ? localStream.getAudioTracks() : [];
        if (!tracks.length) return "No audio track";
        var track = tracks[0];
        var state = track.readyState || "unknown";
        var flags = [state];
        if (localMuted || !track.enabled) flags.push("muted");
        if (track.muted) flags.push("source muted");
        var settings = track.getSettings ? track.getSettings() : {};
        if (settings.sampleRate) flags.push(settings.sampleRate + " Hz");
        if (settings.channelCount) flags.push(settings.channelCount + " ch");
        return (track.label || "Microphone") + " · " + flags.join(" · ");
    }

    function selectedOutputDescription() {
        var select = id("vc-output-device");
        if (!select || select.selectedIndex < 0) return "System default";
        return select.options[select.selectedIndex].textContent || "System default";
    }

    function statValue(stats, key) {
        var value = stats && stats[key];
        return typeof value === "number" && isFinite(value) ? value : null;
    }

    function bitrateFromDelta(current, previous, elapsedMs) {
        if (current === null || previous === null || !(elapsedMs > 0) || current < previous) return null;
        return ((current - previous) * 8 / elapsedMs); // kbps: bits per ms == kilobits per second
    }

    async function collectPeerDiagnostics(peerId, entry) {
        var pc = entry && entry.pc;
        var snapshot = {
            name: entry && entry.name || "Friend",
            connection: pc && pc.connectionState || "unknown",
            ice: pc && pc.iceConnectionState || "unknown",
            signaling: pc && pc.signalingState || "unknown",
            rttMs: null, jitterMs: null, lossPercent: null,
            rxKbps: null, txKbps: null, inboundBytes: null, outboundBytes: null,
            codec: "—", route: "unknown", protocol: "—", audioLevel: null, localMicLevel: null,
            remoteAudioTracks: 0, error: ""
        };
        if (!pc || typeof pc.getStats !== "function") {
            snapshot.error = "WebRTC stats unavailable in this browser";
            entry.diagStats = snapshot;
            return snapshot;
        }
        try {
            var report = await pc.getStats();
            if (entry.closed || pcMap[String(peerId)] !== entry) return null;
            var all = [];
            var byId = {};
            report.forEach(function (item) {
                all.push(item);
                if (item && item.id) byId[item.id] = item;
            });
            function find(type, predicate) {
                for (var index = 0; index < all.length; index++) {
                    var item = all[index];
                    if (item && item.type === type && (!predicate || predicate(item))) return item;
                }
                return null;
            }
            function findAll(type, predicate) {
                return all.filter(function (item) {
                    return item && item.type === type && (!predicate || predicate(item));
                });
            }
            function sumStat(records, key) {
                var total = 0, found = false;
                records.forEach(function (item) {
                    var value = statValue(item, key);
                    if (value !== null) { total += value; found = true; }
                });
                return found ? total : null;
            }
            var inboundStreams = findAll("inbound-rtp", function (item) {
                return (item.kind || item.mediaType) === "audio" && !item.isRemote;
            });
            var outboundStreams = findAll("outbound-rtp", function (item) {
                return (item.kind || item.mediaType) === "audio" && !item.isRemote;
            });
            var inbound = inboundStreams[0] || null;
            var outbound = outboundStreams[0] || null;
            var remoteInbound = find("remote-inbound-rtp", function (item) {
                return (item.kind || item.mediaType) === "audio";
            });
            var localAudioSource = find("media-source", function (item) {
                return (item.kind || item.mediaType) === "audio";
            });
            var transport = find("transport", function (item) { return !!item.selectedCandidatePairId; });
            var pair = transport && byId[transport.selectedCandidatePairId];
            if (!pair) pair = find("candidate-pair", function (item) {
                return item.selected === true || (item.nominated === true && item.state === "succeeded");
            });
            var localCandidate = pair && byId[pair.localCandidateId];
            var remoteCandidate = pair && byId[pair.remoteCandidateId];
            var candidateTypes = [localCandidate && localCandidate.candidateType,
                                  remoteCandidate && remoteCandidate.candidateType].filter(Boolean);
            if (candidateTypes.length) {
                snapshot.route = candidateTypes.indexOf("relay") >= 0 ? "TURN relay" : "Direct / STUN";
            }
            snapshot.protocol = (pair && pair.protocol ? String(pair.protocol).toUpperCase() : "—");
            var rtt = statValue(pair, "currentRoundTripTime");
            if (rtt === null) rtt = statValue(remoteInbound, "roundTripTime");
            if (rtt !== null) snapshot.rttMs = Math.round(rtt * 1000);
            var jitter = statValue(inbound, "jitter");
            var received = sumStat(inboundStreams, "packetsReceived");
            var lost = sumStat(inboundStreams, "packetsLost");
            if (received !== null && lost !== null && received + Math.max(0, lost) > 0) {
                snapshot.lossPercent = Math.max(0, lost) * 100 / (received + Math.max(0, lost));
            } else if (remoteInbound && typeof remoteInbound.fractionLost === "number") {
                snapshot.lossPercent = Math.max(0, remoteInbound.fractionLost) * 100;
            }
            snapshot.inboundBytes = sumStat(inboundStreams, "bytesReceived");
            snapshot.outboundBytes = sumStat(outboundStreams, "bytesSent");
            var jitterValues = inboundStreams.map(function (item) { return statValue(item, "jitter"); })
                .filter(function (value) { return value !== null; });
            if (jitterValues.length) jitter = Math.max.apply(Math, jitterValues);
            if (jitter !== null) snapshot.jitterMs = Math.round(jitter * 1000 * 10) / 10;
            var now = Date.now();
            var previous = entry.diagPrevious || null;
            var elapsed = previous ? now - previous.at : 0;
            snapshot.rxKbps = bitrateFromDelta(snapshot.inboundBytes, previous && previous.inboundBytes, elapsed);
            snapshot.txKbps = bitrateFromDelta(snapshot.outboundBytes, previous && previous.outboundBytes, elapsed);
            entry.diagPrevious = {at: now, inboundBytes: snapshot.inboundBytes, outboundBytes: snapshot.outboundBytes};
            var codec = (inbound && inbound.codecId && byId[inbound.codecId]) ||
                        (outbound && outbound.codecId && byId[outbound.codecId]);
            if (codec && codec.mimeType) snapshot.codec = String(codec.mimeType).replace(/^audio\//i, "");
            var remoteLevels = inboundStreams.map(function (item) { return statValue(item, "audioLevel"); })
                .filter(function (value) { return value !== null; });
            if (remoteLevels.length) snapshot.audioLevel = Math.max.apply(Math, remoteLevels);
            if (localAudioSource && typeof localAudioSource.audioLevel === "number") snapshot.localMicLevel = localAudioSource.audioLevel;
            if (pc.getReceivers) {
                snapshot.remoteAudioTracks = pc.getReceivers().filter(function (receiver) {
                    return receiver.track && receiver.track.kind === "audio" && receiver.track.readyState === "live";
                }).length;
            }
        } catch (error) {
            snapshot.error = error && error.message ? error.message : "Unable to read WebRTC stats";
        }
        entry.diagStats = snapshot;
        return snapshot;
    }

    function averageMetric(snapshots, key) {
        var values = snapshots.map(function (snapshot) {
            return snapshot && typeof snapshot[key] === "number" && isFinite(snapshot[key]) ? snapshot[key] : null;
        }).filter(function (value) { return value !== null; });
        if (!values.length) return null;
        return values.reduce(function (sum, value) { return sum + value; }, 0) / values.length;
    }

    function sumMetric(snapshots, key) {
        var found = false, total = 0;
        snapshots.forEach(function (snapshot) {
            if (snapshot && typeof snapshot[key] === "number" && isFinite(snapshot[key])) {
                total += snapshot[key]; found = true;
            }
        });
        return found ? total : null;
    }

    function recordDiagnosticQualitySample() {
        var peerIds = Object.keys(pcMap);
        if (!peerIds.length) return;
        var snapshots = peerIds.map(function (peerId) { return pcMap[peerId] && pcMap[peerId].diagStats; }).filter(Boolean);
        if (!snapshots.length) return;
        var connected = peerIds.filter(function (peerId) { return pcMap[peerId] && peerIsConnected(pcMap[peerId]); }).length;
        var metrics = {
            peer_count: peerIds.length,
            connected_peers: connected,
            avg_rtt_ms: averageMetric(snapshots, "rttMs"),
            avg_jitter_ms: averageMetric(snapshots, "jitterMs"),
            avg_loss_percent: averageMetric(snapshots, "lossPercent"),
            rx_kbps: sumMetric(snapshots, "rxKbps"),
            tx_kbps: sumMetric(snapshots, "txKbps"),
            relay_peers: snapshots.filter(function (snapshot) { return snapshot.route === "TURN relay"; }).length,
            remote_audio_tracks: sumMetric(snapshots, "remoteAudioTracks")
        };
        var parts = [connected + "/" + peerIds.length + " peers connected"];
        parts.push("RTT " + (metrics.avg_rtt_ms === null ? "—" : Math.round(metrics.avg_rtt_ms) + " ms"));
        parts.push("jitter " + (metrics.avg_jitter_ms === null ? "—" : Number(metrics.avg_jitter_ms).toFixed(1) + " ms"));
        parts.push("loss " + (metrics.avg_loss_percent === null ? "—" : Number(metrics.avg_loss_percent).toFixed(2) + "%"));
        parts.push("send " + formatRate(metrics.tx_kbps) + " / receive " + formatRate(metrics.rx_kbps));
        recordDiagnosticEvent("Quality sample", parts.join(" · "), metrics);
    }

    async function refreshDiagnostics() {
        if (!joined || diagnosticRefreshInFlight) return;
        diagnosticRefreshInFlight = true;
        try {
            var peerIds = Object.keys(pcMap);
            await Promise.all(peerIds.map(function (peerId) {
                var entry = pcMap[peerId];
                return collectPeerDiagnostics(peerId, entry).catch(function () { return null; });
            }));
            if (joined && peerIds.length && Date.now() - diagnosticLastSampleAt >= 30000) {
                diagnosticLastSampleAt = Date.now();
                recordDiagnosticQualitySample();
            }
        } finally {
            diagnosticRefreshInFlight = false;
        }
    }

    function startDiagnosticPolling() {
        if (!joined || diagnosticTimer) return;
        refreshDiagnostics();
        diagnosticTimer = window.setInterval(function () { refreshDiagnostics(); }, 15000);
    }

    function stopDiagnosticPolling() {
        if (diagnosticTimer) window.clearInterval(diagnosticTimer);
        diagnosticTimer = null;
    }

    function setButtons() {
        id("vc-join").disabled = joined;
        id("vc-leave").disabled = !joined;
        id("vc-mute").disabled = !joined;
        id("vc-unmute").disabled = !joined;
        id("vc-share").disabled = !joined || !navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia;
        id("vc-stop-share").disabled = !screenStream;
    }

    function saveDevicePreference(key, value) {
        try {
            if (value) window.localStorage.setItem(key, value);
            else window.localStorage.removeItem(key);
        } catch (ignoreSaveDevicePreference) {}
    }

    function outputSelectionSupported() {
        var probe = document.createElement("audio");
        return typeof probe.setSinkId === "function";
    }

    function renderDeviceOptions(select, devices, selectedId, kind) {
        if (!select) return;
        select.innerHTML = "";
        var defaultOption = node("option", "", "System default");
        defaultOption.value = "";
        select.appendChild(defaultOption);
        var usable = devices.filter(function (device) {
            return device.deviceId && device.deviceId !== "default" && device.deviceId !== "communications";
        });
        var seen = {};
        usable.forEach(function (device, index) {
            if (seen[device.deviceId]) return;
            seen[device.deviceId] = true;
            var option = node("option", "", device.label || (kind === "audioinput" ? "Microphone " : "Speaker ") + (index + 1));
            option.value = device.deviceId;
            select.appendChild(option);
        });
        if (selectedId && !seen[selectedId]) {
            var unavailable = node("option", "", "Saved device (unavailable)");
            unavailable.value = selectedId;
            select.appendChild(unavailable);
        }
        select.value = selectedId || "";
    }

    async function refreshAudioDeviceOptions() {
        var inputSelect = id("vc-input-device");
        var outputSelect = id("vc-output-device");
        var media = navigator.mediaDevices;
        if (!inputSelect || !outputSelect) return;
        var canEnumerate = !!(media && media.enumerateDevices);
        inputSelect.disabled = !canEnumerate || !media.getUserMedia;
        outputSelect.disabled = !canEnumerate || !outputSelectionSupported();
        outputSelect.title = outputSelectionSupported() ? "Choose where voice audio plays" : "This browser does not support selecting an audio output device";
        var outputPicker = id("vc-output-pick");
        if (outputPicker) outputPicker.hidden = !(media && typeof media.selectAudioOutput === "function");
        if (!canEnumerate) return;
        try {
            var devices = await media.enumerateDevices();
            var inputs = devices.filter(function (device) { return device.kind === "audioinput"; });
            var outputs = devices.filter(function (device) { return device.kind === "audiooutput"; });
            var visibleOutputs = outputs.filter(function (device) {
                return device.deviceId && device.deviceId !== "default" && device.deviceId !== "communications";
            });
            if (selectedOutputDeviceId && visibleOutputs.length && !visibleOutputs.some(function (device) {
                return device.deviceId === selectedOutputDeviceId;
            })) {
                selectedOutputDeviceId = "";
                saveDevicePreference(outputPreferenceKey, "");
                mediaElementsForOutput().forEach(function (element) {
                    applyOutputToElement(element, "").catch(function () {});
                });
                note("Your selected speaker was disconnected. Using the system default.");
            }
            renderDeviceOptions(inputSelect, inputs, selectedInputDeviceId, "audioinput");
            renderDeviceOptions(outputSelect, outputs, selectedOutputDeviceId, "audiooutput");
        } catch (error) {
            note("Unable to list audio devices: " + error.message);
        }
    }

    function mediaElementsForOutput() {
        var elements = app.querySelectorAll(".vc-remote-audio, .vc-screen-card video");
        return Array.prototype.slice.call(elements);
    }

    async function applyOutputToElement(element, deviceId) {
        if (!element || typeof element.setSinkId !== "function") return;
        await element.setSinkId(deviceId || "");
    }

    async function chooseOutputDevice(deviceId) {
        var previous = selectedOutputDeviceId;
        if (!outputSelectionSupported()) {
            note("This browser does not support selecting an audio output device.");
            return;
        }
        var elements = mediaElementsForOutput();
        var changedElements = [];
        try {
            for (var i = 0; i < elements.length; i++) {
                await applyOutputToElement(elements[i], deviceId);
                changedElements.push(elements[i]);
            }
            selectedOutputDeviceId = deviceId || "";
            saveDevicePreference(outputPreferenceKey, selectedOutputDeviceId);
            recordDiagnosticEvent("Speaker changed", selectedOutputDescription());
            note(elements.length ? "Speaker changed." : "Speaker selected for this call.");
        } catch (error) {
            for (var r = changedElements.length - 1; r >= 0; r--) {
                try { await applyOutputToElement(changedElements[r], previous); } catch (ignoreOutputRollback) {}
            }
            selectedOutputDeviceId = previous;
            var select = id("vc-output-device");
            if (select) select.value = previous;
            note("Unable to change speaker: " + error.message);
        }
    }

    async function openOutputDevicePicker() {
        var media = navigator.mediaDevices;
        if (!media || typeof media.selectAudioOutput !== "function") {
            note("This browser does not provide a speaker chooser.");
            return;
        }
        try {
            // Call the browser picker directly from the click handler so its
            // required transient user activation is still available.
            var chosen = await media.selectAudioOutput(selectedOutputDeviceId ? {deviceId: selectedOutputDeviceId} : undefined);
            if (!chosen || !chosen.deviceId) return;
            await chooseOutputDevice(chosen.deviceId);
            await refreshAudioDeviceOptions();
        } catch (error) {
            if (error && error.name === "NotAllowedError") note("Speaker selection was cancelled or not permitted.");
            else note("Unable to open the speaker chooser: " + error.message);
        }
    }

    function selectedMicrophoneConstraints(deviceId) {
        return {audio: deviceId ? {deviceId: {exact: deviceId}} : true, video: false};
    }

    async function acquireMicrophoneWithFallback() {
        try {
            return await navigator.mediaDevices.getUserMedia(selectedMicrophoneConstraints(selectedInputDeviceId));
        } catch (error) {
            if (!selectedInputDeviceId) throw error;
            selectedInputDeviceId = "";
            saveDevicePreference(inputPreferenceKey, "");
            var select = id("vc-input-device");
            if (select) select.value = "";
            note("Your saved microphone is unavailable. Using the system default instead.");
            return await navigator.mediaDevices.getUserMedia(selectedMicrophoneConstraints(""));
        }
    }

    async function chooseInputDevice(deviceId) {
        var nextDeviceId = deviceId || "";
        var previousDeviceId = selectedInputDeviceId;
        if (nextDeviceId === previousDeviceId || microphoneSwitchInFlight) return;
        if (!joined) {
            selectedInputDeviceId = nextDeviceId;
            saveDevicePreference(inputPreferenceKey, selectedInputDeviceId);
            note("Microphone selected for your next voice connection.");
            return;
        }
        microphoneSwitchInFlight = true;
        var replacement = null;
        var replacedSenders = [];
        var previousStream = localStream;
        var previousTrack = previousStream && previousStream.getAudioTracks()[0];
        var select = id("vc-input-device");
        if (select) select.disabled = true;
        try {
            replacement = await navigator.mediaDevices.getUserMedia(selectedMicrophoneConstraints(nextDeviceId));
            var nextTrack = replacement.getAudioTracks()[0];
            if (!nextTrack) throw new Error("No microphone was returned by the browser");
            nextTrack.enabled = !localMuted;
            var peers = Object.keys(pcMap);
            for (var i = 0; i < peers.length; i++) {
                var entry = pcMap[peers[i]];
                if (!entry || entry.closed) continue;
                var senders = entry.pc.getSenders ? entry.pc.getSenders() : [];
                var audioSender = senders.find ? senders.find(function (sender) {
                    return sender.track && sender.track.kind === "audio";
                }) : null;
                if (audioSender && typeof audioSender.replaceTrack === "function") {
                    var oldTrack = audioSender.track;
                    await audioSender.replaceTrack(nextTrack);
                    replacedSenders.push({sender: audioSender, track: oldTrack});
                } else {
                    entry.pc.addTrack(nextTrack, replacement);
                }
            }
            localStream = replacement;
            attachMicrophoneHandlers(replacement);
            selectedInputDeviceId = nextDeviceId;
            saveDevicePreference(inputPreferenceKey, selectedInputDeviceId);
            recordDiagnosticEvent("Microphone changed", localMicrophoneDescription());
            if (previousStream) previousStream.getTracks().forEach(function (track) { try { track.stop(); } catch (ignoreOldMic) {} });
            status(localMuted ? "In voice · muted" : "In voice · microphone on");
            note("Microphone changed.");
            refreshAudioDeviceOptions();
        } catch (error) {
            for (var r = replacedSenders.length - 1; r >= 0; r--) {
                try { await replacedSenders[r].sender.replaceTrack(replacedSenders[r].track || previousTrack || null); } catch (ignoreRollback) {}
            }
            if (replacement) replacement.getTracks().forEach(function (track) { try { track.stop(); } catch (ignoreNewMic) {} });
            if (select) select.value = previousDeviceId;
            note("Unable to change microphone: " + error.message);
        } finally {
            microphoneSwitchInFlight = false;
            if (select) select.disabled = !navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices;
        }
    }

    function sendSignal(peerId, kind, data, suppliedClientId) {
        peerId = String(peerId);
        // Per-peer ordering matters: the SDP description must reach the server
        // before candidates for that description. Retries reuse client_id so a
        // lost HTTP response cannot create duplicate server-side messages.
        var previous = signalOutQueues[peerId] || Promise.resolve(true);
        var clientId = suppliedClientId || newSignalClientId();
        // Tag each message with this connection's identity (and the identity of
        // the remote connection it answers). The receiver uses the tags to drop
        // signals meant for a connection that has since been rebuilt.
        var tagEntry = pcMap[peerId];
        var baseData = data && typeof data.toJSON === "function" ? data.toJSON() : (data || {});
        var taggedData = {};
        Object.keys(baseData).forEach(function (key) { taggedData[key] = baseData[key]; });
        if (tagEntry) {
            taggedData.tag = tagEntry.tag;
            if (tagEntry.remoteTag) taggedData.peerTag = tagEntry.remoteTag;
        }
        var next = previous.catch(function () { return false; }).then(async function () {
            var body = encode({csrf: csrf, to: peerId, kind: kind,
                               client_id: clientId, data: JSON.stringify(taggedData)});
            var lastResult = null;
            for (var attempt = 0; attempt < 4; attempt++) {
                lastResult = await requestAsync("POST", "/vc/api/signal", body);
                if (lastResult.code >= 200 && lastResult.code < 300 && lastResult.data && lastResult.data.ok) {
                    return true;
                }
                var retryable = lastResult.code === 0 || lastResult.code === 408 || lastResult.code >= 500;
                if (!retryable || attempt === 3) break;
                await waitFor(250 * Math.pow(2, attempt));
            }
            var message = lastResult && lastResult.data && lastResult.data.error;
            note(message || "Voice signaling failed. Retrying during the next connection check.");
            return false;
        });
        signalOutQueues[peerId] = next.catch(function (error) {
            note("Voice signaling failed: " + error.message);
            return false;
        });
        return signalOutQueues[peerId];
    }

    async function acknowledgeSignals(signalIds) {
        if (!signalIds || !signalIds.length) return true;
        var body = encode({csrf: csrf, ids: JSON.stringify(signalIds.slice(0, 100))});
        for (var attempt = 0; attempt < 4; attempt++) {
            var result = await requestAsync("POST", "/vc/api/signals/ack", body);
            if (result.code >= 200 && result.code < 300 && result.data && result.data.ok) return true;
            var retryable = result.code === 0 || result.code === 408 || result.code >= 500;
            if (!retryable || attempt === 3) break;
            await waitFor(300 * Math.pow(2, attempt));
        }
        return false;
    }

    function queuePeerOperation(entry, operation) {
        // WebRTC state transitions must not overlap. Local negotiation events
        // and remote SDP messages can otherwise race one another.
        var next = entry.operationQueue.then(operation, operation);
        entry.operationQueue = next.catch(function () {});
        return next;
    }

    function hasIceUsernameFragment(description, candidate) {
        var fragment = candidate && candidate.usernameFragment;
        if (!fragment || !description || !description.sdp) return true;
        return description.sdp.indexOf("a=ice-ufrag:" + fragment) >= 0;
    }

    async function flushPendingCandidates(entry) {
        var pc = entry.pc;
        if (!pc.remoteDescription || !pc.remoteDescription.type) return;
        var waiting = entry.pendingCandidates.splice(0);
        for (var i = 0; i < waiting.length; i++) {
            var candidate = waiting[i];
            if (!hasIceUsernameFragment(pc.remoteDescription, candidate)) continue;
            try {
                await pc.addIceCandidate(candidate);
            } catch (error) {
                // Candidates from an ignored/rolled-back offer can arrive after
                // the replacement SDP. They are stale, not a fatal call error.
                if (error && (error.name === "OperationError" || error.name === "InvalidStateError")) continue;
                throw error;
            }
        }
    }

    async function publishLocalDescription(peerId, entry) {
        var pc = entry.pc;
        var localDescription = pc.localDescription;
        if (!localDescription || !localDescription.type || !localDescription.sdp) {
            throw new Error("The browser did not produce a valid local voice description.");
        }
        // ICE can begin gathering as soon as setLocalDescription runs. Hold
        // candidates until the matching SDP has been accepted by the server.
        var descriptionKey = localDescription.type + "|" + localDescription.sdp;
        if (entry.outboundDescriptionKey !== descriptionKey) {
            entry.outboundDescriptionKey = descriptionKey;
            entry.outboundDescriptionClientId = newSignalClientId();
        }
        var sent = await sendSignal(peerId, "description", localDescription, entry.outboundDescriptionClientId);
        entry.outboundDescriptionReady = sent;
        if (sent) {
            if (entry.descriptionRetryTimer) window.clearTimeout(entry.descriptionRetryTimer);
            entry.descriptionRetryTimer = null;
            await flushOutgoingCandidates(peerId, entry);
        } else if (!entry.closed && !entry.descriptionRetryTimer) {
            // Retrying the current local SDP is safe even if its HTTP response
            // was lost; the server's client_id ledger suppresses duplicate posts.
            entry.descriptionRetryTimer = window.setTimeout(function () {
                entry.descriptionRetryTimer = null;
                if (!entry.closed && joined) publishLocalDescription(peerId, entry);
            }, 1800);
        }
        return sent;
    }

    async function flushOutgoingCandidates(peerId, entry) {
        if (!entry.outboundDescriptionReady || !entry.outgoingCandidates.length || entry.closed) return;
        var waiting = entry.outgoingCandidates.splice(0);
        for (var i = 0; i < waiting.length; i++) {
            var sent = await sendSignal(peerId, "candidate", waiting[i]);
            if (!sent) {
                entry.outgoingCandidates = waiting.slice(i).concat(entry.outgoingCandidates);
                if (!entry.candidateRetryTimer) {
                    entry.candidateRetryTimer = window.setTimeout(function () {
                        entry.candidateRetryTimer = null;
                        flushOutgoingCandidates(peerId, entry);
                    }, 1800);
                }
                break;
            }
        }
    }

    function scheduleNegotiation(peerId, entry) {
        var pc = entry.pc;
        entry.negotiationPending = true;
        if (entry.negotiationScheduled || entry.closed) return;
        entry.negotiationScheduled = true;
        var operation = entry.operationQueue.then(async function () {
            entry.negotiationScheduled = false;
            if (entry.closed || !entry.negotiationPending || pc.signalingState !== "stable") return;
            // Pick one deterministic initial offerer. This avoids both clients
            // creating their first offer at exactly the same time, including on
            // older WebRTC implementations with weaker rollback support.
            if (!entry.initialNegotiationDone && !entry.polite) return;
            entry.negotiationPending = false;
            entry.makingOffer = true;
            entry.outboundDescriptionReady = false;
            try {
                var restartThisOffer = !!entry.pendingIceRestart;
                var offerOptions = restartThisOffer ? {iceRestart: true} : undefined;
                await pc.setLocalDescription(await pc.createOffer(offerOptions));
                var published = await publishLocalDescription(peerId, entry);
                if (published && restartThisOffer) entry.pendingIceRestart = false;
            } catch (error) {
                note("Could not negotiate with " + entry.name + ": " + error.message);
            } finally {
                entry.makingOffer = false;
                if (entry.negotiationPending && pc.signalingState === "stable") {
                    scheduleNegotiation(peerId, entry);
                }
            }
        });
        entry.operationQueue = operation.catch(function (error) {
            entry.negotiationScheduled = false;
            note("Could not negotiate with " + entry.name + ": " + error.message);
        });
    }

    function clearPeerRecovery(entry) {
        if (entry && entry.iceRecoveryTimer) {
            window.clearTimeout(entry.iceRecoveryTimer);
            entry.iceRecoveryTimer = null;
        }
    }

    function peerIsConnected(entry) {
        return !!entry && (entry.pc.connectionState === "connected" || entry.pc.iceConnectionState === "connected" ||
            entry.pc.iceConnectionState === "completed");
    }

    function scheduleIceRecovery(peerId, entry, immediate) {
        if (!joined || !entry || entry.closed || entry.iceRecoveryTimer) return;
        var delay = immediate ? 900 : 5500;
        entry.iceRecoveryTimer = window.setTimeout(function () {
            entry.iceRecoveryTimer = null;
            if (!joined || entry.closed || pcMap[String(peerId)] !== entry) return;
            if (peerIsConnected(entry)) {
                entry.iceRestartAttempts = 0;
                entry.pendingIceRestart = false;
                return;
            }
            if (navigator.onLine === false) {
                note("Network is offline. Filed will retry the voice connection when it returns.");
                scheduleIceRecovery(peerId, entry, true);
                return;
            }
            // The polite side is the deterministic offerer in this mesh. Let it
            // own ICE restarts so both browsers do not continuously restart at once.
            if (!entry.polite) {
                scheduleIceRecovery(peerId, entry, true);
                return;
            }
            entry.iceRestartAttempts = (entry.iceRestartAttempts || 0) + 1;
            if (entry.iceRestartAttempts > 5) {
                note("Rebuilding the voice connection to " + entry.name + "…");
                sendSignal(peerId, "hangup", {});
                removePeer(peerId);
                window.setTimeout(function () {
                    if (joined) ensurePeer({user_id: peerId, username: entry.name});
                }, 350);
                return;
            }
            entry.pendingIceRestart = true;
            note("Restoring voice connection to " + entry.name + " (attempt " + entry.iceRestartAttempts + ")…");
            scheduleNegotiation(peerId, entry);
            // Wait for the ICE restart to finish before scheduling another one.
            entry.iceRecoveryTimer = window.setTimeout(function () {
                entry.iceRecoveryTimer = null;
                if (peerIsConnected(entry)) {
                    entry.iceRestartAttempts = 0;
                    entry.pendingIceRestart = false;
                } else {
                    scheduleIceRecovery(peerId, entry, true);
                }
            }, 12000);
        }, delay);
    }

    function isPeerListed(peerId) {
        return lastOnline.some(function (person) { return String(person.user_id) === String(peerId); });
    }

    function markPeerConnected(peerId, entry) {
        if (!entry.diagEverConnected) recordDiagnosticEvent("Peer connected", entry.name);
        else if (entry.diagWasDisconnected) recordDiagnosticEvent("Peer reconnected", entry.name);
        entry.diagEverConnected = true;
        entry.diagWasDisconnected = false;
        if (!entry.diagConnectedSince) entry.diagConnectedSince = Date.now();
        entry.diagLastConnectedAt = Date.now();
        clearPeerRecovery(entry);
        if (entry.connectTimer) { window.clearTimeout(entry.connectTimer); entry.connectTimer = null; }
        entry.iceRestartAttempts = 0;
        entry.pendingIceRestart = false;
        peerRebuilds[String(peerId)] = 0;
    }

    // A connection that never reaches "connected" (lost offer, stuck ICE) is
    // never reported as failed by the browser, so it used to stay silent
    // forever. This watchdog rebuilds it with growing delays.
    function scheduleConnectWatchdog(peerId, entry) {
        if (entry.connectTimer) window.clearTimeout(entry.connectTimer);
        var attempts = peerRebuilds[String(peerId)] || 0;
        var delay = (entry.polite ? 15000 : 40000) + Math.min(attempts, 4) * 10000;
        entry.connectTimer = window.setTimeout(function () {
            entry.connectTimer = null;
            if (!joined || entry.closed || pcMap[String(peerId)] !== entry || peerIsConnected(entry)) return;
            if (navigator.onLine === false || !isPeerListed(peerId)) {
                scheduleConnectWatchdog(peerId, entry);
                return;
            }
            rebuildPeer(peerId, entry);
        }, delay);
    }

    function rebuildPeer(peerId, entry) {
        peerId = String(peerId);
        peerRebuilds[peerId] = (peerRebuilds[peerId] || 0) + 1;
        recordDiagnosticEvent("Connection rebuilt", entry.name + " · rebuild " + peerRebuilds[peerId]);
        if (peerRebuilds[peerId] >= 2 && !hasTurn) {
            note("Still cannot reach " + entry.name + " directly. This network may need a TURN relay (FILED_ICE_SERVERS).");
        } else {
            note("Rebuilding the voice connection to " + entry.name + "…");
        }
        var name = entry.name;
        // The polite side is the one that offers, so only the other side has
        // to ask for a fresh offer; the polite side's new offer is itself the
        // signal (its new tag makes the peer rebuild).
        if (!entry.polite) sendSignal(peerId, "hangup", {});
        removePeer(peerId);
        window.setTimeout(function () {
            if (joined && isPeerListed(peerId) && !pcMap[peerId]) ensurePeer({user_id: peerId, username: name});
        }, 300);
    }

    function dropAudio(entry, key) {
        var el = entry.audioEls[key];
        if (!el) return;
        if (el.parentNode) el.parentNode.removeChild(el);
        delete entry.audioEls[key];
        var at = blockedAudio.indexOf(el);
        if (at >= 0) blockedAudio.splice(at, 1);
    }

    function dropVideo(entry) {
        if (entry.video && entry.video.parentNode && entry.video.parentNode.parentNode) {
            entry.video.parentNode.parentNode.removeChild(entry.video.parentNode);
        }
        entry.video = null;
    }

    function watchStream(entry, stream) {
        if (stream.__filedWatched) return;
        stream.__filedWatched = true;
        stream.onremovetrack = function () {
            if (!stream.getAudioTracks().length) dropAudio(entry, stream.id || "default");
            if (!stream.getVideoTracks().length) dropVideo(entry);
        };
    }

    function startAudio(entry, el) {
        var played = el.play();
        if (played && played.catch) played.catch(function () {
            note("Remote audio is paused. Click anywhere on the page to resume it.");
            if (blockedAudio.indexOf(el) < 0) blockedAudio.push(el);
            if (window.FILED_AUDIO && window.FILED_AUDIO.reportFailure) {
                window.FILED_AUDIO.reportFailure(el, "Remote audio could not start. Trying alternate playback automatically.");
            }
        });
    }

    function resumeBlockedAudio() {
        if (!blockedAudio.length) return;
        blockedAudio.slice().forEach(function (el) {
            var resumed = el.play();
            if (resumed && resumed.then) {
                resumed.then(function () {
                    var at = blockedAudio.indexOf(el);
                    if (at >= 0) blockedAudio.splice(at, 1);
                    if (!blockedAudio.length) note("");
                }, function () {});
            }
        });
    }
    ["click", "keydown", "touchstart"].forEach(function (name) {
        document.addEventListener(name, resumeBlockedAudio, true);
    });

    function removePeer(peerId) {
        var entry = pcMap[String(peerId)];
        if (!entry) return;
        recordDiagnosticEvent("Peer connection closed", entry.name || ("User " + peerId));
        entry.closed = true;
        if (entry.connectTimer) window.clearTimeout(entry.connectTimer);
        entry.connectTimer = null;
        clearPeerRecovery(entry);
        if (entry.candidateRetryTimer) window.clearTimeout(entry.candidateRetryTimer);
        if (entry.descriptionRetryTimer) window.clearTimeout(entry.descriptionRetryTimer);
        entry.candidateRetryTimer = null;
        entry.descriptionRetryTimer = null;
        try { entry.pc.ontrack = null; entry.pc.onicecandidate = null; entry.pc.close(); } catch (ignore) {}
        Object.keys(entry.audioEls).forEach(function (key) { dropAudio(entry, key); });
        dropVideo(entry);
        delete pcMap[String(peerId)];
    }

    function ensurePeer(person) {
        var peerId = String(person.user_id || person.id || "");
        if (!peerId || peerId === selfId || !RTCPeer) return null;
        if (pcMap[peerId]) return pcMap[peerId];
        var pc = new RTCPeer({iceServers: iceServers, iceCandidatePoolSize: 4});
        var entry = {
            pc: pc,
            name: person.username || person.name || "Friend",
            polite: selfId.localeCompare(peerId) > 0,
            makingOffer: false,
            ignoreOffer: false,
            settingAnswer: false,
            initialNegotiationDone: false,
            negotiationPending: false,
            negotiationScheduled: false,
            operationQueue: Promise.resolve(),
            outboundDescriptionReady: false,
            outboundDescriptionKey: "",
            outboundDescriptionClientId: "",
            outgoingCandidates: [],
            pendingCandidates: [],
            seenSignalIds: {},
            iceRecoveryTimer: null,
            iceRestartAttempts: 0,
            pendingIceRestart: false,
            candidateRetryTimer: null,
            descriptionRetryTimer: null,
            closed: false,
            tag: newTag(),
            remoteTag: "",
            missingSince: 0,
            connectTimer: null,
            audioEls: {},
            video: null,
            diagPrevious: null,
            diagStats: null,
            diagEverConnected: false
        };
        pcMap[peerId] = entry;
        recordDiagnosticEvent("Peer connecting", entry.name);
        scheduleConnectWatchdog(peerId, entry);
        pc.onicecandidate = function (event) {
            if (entry.closed) return;
            // Send the end-of-candidates marker as well as individual ICE
            // candidates; some browsers benefit from an explicit completion.
            var candidate = event.candidate ?
                (event.candidate.toJSON ? event.candidate.toJSON() : event.candidate) :
                {candidate: "", sdpMid: null, sdpMLineIndex: 0};
            if (!entry.outboundDescriptionReady) entry.outgoingCandidates.push(candidate);
            else sendSignal(peerId, "candidate", candidate).then(function (sent) {
                if (!sent && !entry.closed) {
                    entry.outgoingCandidates.push(candidate);
                    flushOutgoingCandidates(peerId, entry);
                }
            });
        };
        pc.onnegotiationneeded = function () {
            scheduleNegotiation(peerId, entry);
        };
        pc.onsignalingstatechange = function () {
            if (pc.signalingState === "stable" && entry.negotiationPending) {
                scheduleNegotiation(peerId, entry);
            }
        };
        pc.ontrack = function (event) {
            var stream = event.streams && event.streams[0];
            if (!stream && window.MediaStream && event.track) {
                stream = new MediaStream([event.track]);
            }
            if (!stream) return;
            watchStream(entry, stream);
            if (event.track.kind === "audio") {
                // One element per remote stream. Screen-share audio arrives as a
                // second stream and must not replace the person's voice.
                var streamKey = stream.id || "default";
                var audioEl = entry.audioEls[streamKey];
                if (!audioEl) {
                    audioEl = document.createElement("audio");
                    audioEl.autoplay = true;
                    audioEl.playsInline = true;
                    audioEl.className = "vc-remote-audio";
                    audioEl.setAttribute("aria-label", "Audio from " + entry.name);
                    id("vc-audio").appendChild(audioEl);
                    entry.audioEls[streamKey] = audioEl;
                    applyOutputToElement(audioEl, selectedOutputDeviceId).catch(function (error) {
                        note("Unable to use the selected speaker: " + error.message);
                    });
                }
                audioEl.srcObject = stream;
                startAudio(entry, audioEl);
            } else if (event.track.kind === "video") {
                if (!entry.video) {
                    var card = node("div", "vc-screen-card");
                    var label = node("div", "vc-screen-label", entry.name + "'s screen");
                    entry.video = document.createElement("video");
                    entry.video.autoplay = true;
                    entry.video.playsInline = true;
                    entry.video.controls = true;
                    card.appendChild(label);
                    card.appendChild(entry.video);
                    id("vc-screens").appendChild(card);
                    applyOutputToElement(entry.video, selectedOutputDeviceId).catch(function (error) {
                        note("Unable to use the selected speaker: " + error.message);
                    });
                }
                entry.video.srcObject = stream;
                var videoPromise = entry.video.play();
                if (videoPromise && videoPromise.catch) videoPromise.catch(function () {
                    note("Screen playback is paused.");
                });
                event.track.onended = function () { dropVideo(entry); };
            }
        };
        pc.onconnectionstatechange = function () {
            var nextState = pc.connectionState || "unknown";
            if (entry.diagLastConnectionState !== nextState) {
                recordDiagnosticEvent("Peer connection", entry.name + " · " + nextState);
                entry.diagLastConnectionState = nextState;
            }
            if (nextState === "connected") {
                markPeerConnected(peerId, entry);
                status("Connected · voice channel");
                note("");
            } else if (nextState === "disconnected") {
                entry.diagWasDisconnected = true;
                entry.diagConnectedSince = 0;
                scheduleIceRecovery(peerId, entry, false);
            } else if (nextState === "failed") {
                entry.diagWasDisconnected = true;
                entry.diagConnectedSince = 0;
                scheduleIceRecovery(peerId, entry, true);
            }
        };
        pc.oniceconnectionstatechange = function () {
            var nextIceState = pc.iceConnectionState || "unknown";
            if (entry.diagLastIceState !== nextIceState) {
                recordDiagnosticEvent("ICE state", entry.name + " · " + nextIceState);
                entry.diagLastIceState = nextIceState;
            }
            if (nextIceState === "connected" || nextIceState === "completed") {
                markPeerConnected(peerId, entry);
            } else if (nextIceState === "disconnected") {
                entry.diagWasDisconnected = true;
                entry.diagConnectedSince = 0;
                scheduleIceRecovery(peerId, entry, false);
            } else if (nextIceState === "failed") {
                entry.diagWasDisconnected = true;
                entry.diagConnectedSince = 0;
                scheduleIceRecovery(peerId, entry, true);
            }
        };
        if (localStream) localStream.getTracks().forEach(function (track) { pc.addTrack(track, localStream); });
        if (screenStream) screenStream.getTracks().forEach(function (track) { pc.addTrack(track, screenStream); });
        return entry;
    }

    async function handleSignal(message) {
        var peerId = String(message && message.from || "");
        if (!/^\d{1,12}$/.test(peerId) || peerId === selfId) return true;
        var data = message.data && typeof message.data === "object" ? message.data : {};
        var remoteTag = typeof data.tag === "string" ? data.tag : "";
        var targetTag = typeof data.peerTag === "string" ? data.peerTag : "";
        var signalOrder = message.id ? String(message.id).slice(0, 20) : "";
        function noteSignalOrder() {
            if (signalOrder && (!peerLastSignal[peerId] || signalOrder > peerLastSignal[peerId])) {
                peerLastSignal[peerId] = signalOrder;
            }
        }
        // Redelivery of something already processed (lost ACK) is a no-op.
        if (signalOrder && peerLastSignal[peerId] && signalOrder <= peerLastSignal[peerId]) return true;
        var entry = pcMap[peerId];
        // Addressed to a connection of ours that no longer exists (we rebuilt
        // it or reloaded the page): stale, drop it instead of building on it.
        if (targetTag && (!entry || entry.tag !== targetTag)) { noteSignalOrder(); return true; }
        if (message.kind === "hangup") {
            noteSignalOrder();
            if (entry && entry.remoteTag && remoteTag && remoteTag !== entry.remoteTag) return true;
            if (entry) removePeer(peerId);
            // Refresh who is present; ensurePeer then builds a fresh connection.
            window.setTimeout(function () { if (joined) pollState(); }, 150);
            return true;
        }
        // The other side rebuilt its connection: ours is paired with a dead
        // one (and a new DTLS identity cannot be applied to it), so rebuild too.
        if (message.kind === "description" && entry && entry.remoteTag && remoteTag && remoteTag !== entry.remoteTag) {
            removePeer(peerId);
            entry = null;
        }
        if (!entry) entry = ensurePeer({user_id: peerId, username: message.name});
        if (!entry || entry.closed) return true;
        if (message.kind === "candidate" && entry.remoteTag && remoteTag && remoteTag !== entry.remoteTag) {
            noteSignalOrder();
            return true;
        }
        if (remoteTag && !entry.remoteTag) entry.remoteTag = remoteTag;
        var pc = entry.pc;
        if (message.id && entry.seenSignalIds[message.id]) return true;
        function markSignalSeen() {
            noteSignalOrder();
            if (!message.id) return;
            entry.seenSignalIds[message.id] = true;
            var seenIds = Object.keys(entry.seenSignalIds);
            if (seenIds.length > 160) delete entry.seenSignalIds[seenIds[0]];
        }

        if (message.kind === "description") {
            var description = message.data;
            if (!description || (description.type !== "offer" && description.type !== "answer") ||
                typeof description.sdp !== "string" || !description.sdp.trim()) {
                note("Ignored an invalid voice description from " + entry.name + ".");
                return true;
            }
            try {
                await queuePeerOperation(entry, async function () {
                    if (entry.closed || pc.signalingState === "closed") return;
                    if (description.type === "answer") {
                        // A polite peer may roll back its offer during glare. An
                        // answer to that discarded offer can still be in flight;
                        // applying it in stable state is the common setRemoteDescription
                        // failure reported by browsers. Treat it as stale instead.
                        if (pc.signalingState !== "have-local-offer") return;
                        entry.settingAnswer = true;
                        try {
                            await pc.setRemoteDescription(description);
                        } finally {
                            entry.settingAnswer = false;
                        }
                        entry.ignoreOffer = false;
                        entry.initialNegotiationDone = true;
                        await flushPendingCandidates(entry);
                        if (entry.negotiationPending && pc.signalingState === "stable") {
                            scheduleNegotiation(peerId, entry);
                        }
                        return;
                    }

                    var collision = entry.makingOffer || pc.signalingState !== "stable";
                    entry.ignoreOffer = !entry.polite && collision;
                    if (entry.ignoreOffer) return;
                    if (collision && entry.polite) {
                        if (pc.signalingState === "have-local-offer") {
                            await pc.setLocalDescription({type: "rollback"});
                        } else if (pc.signalingState !== "stable") {
                            // A repeated copy of the same outstanding offer is
                            // harmless; do not attempt another remote-description
                            // transition while an answer is already being formed.
                            if (pc.remoteDescription && pc.remoteDescription.type === "offer" &&
                                pc.remoteDescription.sdp === description.sdp) return;
                            return;
                        }
                    }
                    if (pc.signalingState !== "stable") return;
                    entry.outboundDescriptionReady = false;
                    await pc.setRemoteDescription(description);
                    await flushPendingCandidates(entry);
                    // createAnswer includes all tracks already attached to this
                    // peer. Clear deferred work now; if another track is added
                    // while the answer is being built, its event can set it again.
                    entry.negotiationPending = false;
                    await pc.setLocalDescription(await pc.createAnswer());
                    var answered = await publishLocalDescription(peerId, entry);
                    if (answered) {
                        entry.initialNegotiationDone = true;
                        if (entry.negotiationPending && pc.signalingState === "stable") {
                            scheduleNegotiation(peerId, entry);
                        }
                    }
                });
                markSignalSeen();
                return true;
            } catch (error) {
                note("Voice connection error with " + entry.name + ": " + error.message);
                return false;
            }
        } else if (message.kind === "candidate") {
            if (entry.ignoreOffer || !message.data || typeof message.data !== "object") return true;
            try {
                await queuePeerOperation(entry, async function () {
                    if (entry.closed || pc.signalingState === "closed") return;
                    var candidate = message.data;
                    if (!pc.remoteDescription || !pc.remoteDescription.type) {
                        entry.pendingCandidates.push(candidate);
                        return;
                    }
                    if (!hasIceUsernameFragment(pc.remoteDescription, candidate)) return;
                    try {
                        await pc.addIceCandidate(candidate);
                    } catch (error) {
                        if (error && (error.name === "OperationError" || error.name === "InvalidStateError")) return;
                        throw error;
                    }
                });
                markSignalSeen();
                return true;
            } catch (error) {
                note("Voice ICE connection error with " + entry.name + ": " + error.message);
                return false;
            }
        }
        return true;
    }

    function scheduleSignalPoll(delay) {
        if (!joined) return;
        if (signalTimer) window.clearTimeout(signalTimer);
        signalTimer = window.setTimeout(function () {
            signalTimer = null;
            pollSignals();
        }, delay);
    }

    function pollSignals() {
        if (!joined || signalPollInFlight) return;
        if (signalTimer) { window.clearTimeout(signalTimer); signalTimer = null; }
        signalPollInFlight = true;
        var generation = voiceGeneration;
        request("GET", "/vc/api/signals", null, function (code, data) {
            if (!joined || generation !== voiceGeneration) return;
            if (code !== 200 || !data || !Array.isArray(data.signals)) {
                signalPollFailures += 1;
                signalPollInFlight = false;
                if (code === 401 || code === 403) note("Your Filed session expired. Reload the page and sign in again to keep your voice connection.");
                if (signalPollFailures >= 3 && navigator.onLine !== false) {
                    note("Voice signaling is temporarily unavailable. Retrying automatically.");
                }
                scheduleSignalPoll(Math.min(10000, 700 * Math.pow(2, Math.min(signalPollFailures, 4))));
                return;
            }
            signalPollFailures = 0;
            var messages = data.signals;
            var acknowledgements = [];
            var chain = signalQueue.catch(function () {});
            messages.forEach(function (message) {
                chain = chain.then(async function () {
                    if (!joined || generation !== voiceGeneration) return;
                    var handled = await handleSignal(message);
                    if (handled === false && message && typeof message.id === "string") {
                        // A signal that keeps failing would be redelivered for
                        // minutes. After three attempts drop it and rebuild.
                        signalFailures[message.id] = (signalFailures[message.id] || 0) + 1;
                        if (signalFailures[message.id] >= 3) {
                            delete signalFailures[message.id];
                            handled = true;
                            var failedPeer = String(message.from || "");
                            if (pcMap[failedPeer]) rebuildPeer(failedPeer, pcMap[failedPeer]);
                        }
                    }
                    if (handled !== false && joined && generation === voiceGeneration &&
                        message && typeof message.id === "string") acknowledgements.push(message.id);
                });
            });
            signalQueue = chain.then(async function () {
                if (!joined || generation !== voiceGeneration) return;
                if (acknowledgements.length) {
                    var acknowledged = await acknowledgeSignals(acknowledgements);
                    if (!acknowledged) note("Voice signal acknowledgement failed; messages will be retried safely.");
                }
            }).catch(function (error) {
                note("Voice signaling error: " + error.message);
            });
            signalQueue.then(function () {
                if (generation !== voiceGeneration) return;
                signalPollInFlight = false;
                scheduleSignalPoll(700);
            }, function () {
                if (generation !== voiceGeneration) return;
                signalPollInFlight = false;
                scheduleSignalPoll(1400);
            });
        });
    }

    function renderRoleBadges(roles) {
        var list = node("span", "chat-role-list chat-role-list-small");
        var names = [];
        (roles || []).forEach(function (roleData) {
            roleData = roleData || {};
            var roleName = String(roleData.name || "");
            var badge = node("span", "chat-role-badge chat-role-badge-small" + (roleData.champion ? " chat-role-champion" : ""));
            names.push(roleName);
            if (roleData.champion) {
                badge.appendChild(node("span", "chat-role-crown", "\u265B"));
                var championLabel = node("span", "chat-role-label", roleName);
                championLabel.setAttribute("data-gold-text", roleName);
                badge.appendChild(championLabel);
                list.appendChild(badge);
                return;
            }
            if (roleData.image_url) {
                var icon = document.createElement("img");
                icon.className = "chat-role-icon";
                icon.src = roleData.image_url;
                icon.alt = "";
                icon.loading = "lazy";
                badge.appendChild(icon);
            }
            badge.appendChild(node("span", "chat-role-label", roleName));
            if (/^#[0-9a-f]{6}$/i.test(roleData.color || "")) {
                badge.style.color = roleData.color;
                badge.style.borderColor = roleData.color;
            }
            list.appendChild(badge);
        });
        if (names.length) list.title = names.join(", ");
        return list;
    }

    function renderPeople(online) {
        var previousIds = {};
        lastOnline.forEach(function (person) { previousIds[String(person.user_id)] = person; });
        var nextIds = {};
        (online || []).forEach(function (person) { nextIds[String(person.user_id)] = person; });
        Object.keys(nextIds).forEach(function (peerId) {
            if (peerId !== selfId && !previousIds[peerId]) recordDiagnosticEvent("Participant joined", nextIds[peerId].display_name || nextIds[peerId].username || peerId);
        });
        Object.keys(previousIds).forEach(function (peerId) {
            if (peerId !== selfId && !nextIds[peerId]) recordDiagnosticEvent("Participant left", previousIds[peerId].display_name || previousIds[peerId].username || peerId);
        });
        var box = id("vc-people-list");
        box.innerHTML = "";
        id("vc-count").textContent = String(online.length);
        var peopleSection = app.querySelector ? app.querySelector(".vc-people") : null;
        if (peopleSection && persistentDockActive) peopleSection.hidden = online.length === 0;
        online.forEach(function (person) {
            var row = node("div", "vc-person");
            var dot = node("span", person.muted ? "vc-dot muted" : "vc-dot");
            var isHaxCat = String(person.username || "").trim().toLowerCase() === "haxcat";
            var customColor = !!person.name_color_override && /^#[0-9a-f]{6}$/i.test(person.name_color || "");
            var gold = person.gold === "champion" || person.gold === "shiny" ? person.gold : "";
            var isRootGlowName = !gold && !isHaxCat && !!person.is_root && !customColor;
            var nameClass = isHaxCat ? " vc-haxcat-name" : (isRootGlowName ? " chat-root-name" : "");
            if (gold) nameClass = " gold-name gold-name-" + gold;
            var shownName = person.display_name || person.username;
            var visibleName = shownName + (Number(person.user_id) === Number(selfId) ? " (you)" : "");
            var name = node("span", "vc-person-name" + nameClass, visibleName);
            if (isRootGlowName) name.setAttribute("data-glow-text", visibleName);
            if (gold) name.setAttribute("data-gold-text", visibleName);
            if (shownName !== person.username) name.title = person.username;
            if (!gold && !isHaxCat && (!person.is_root || customColor) && /^#[0-9a-f]{6}$/i.test(person.name_color || "")) {
                name.style.color = person.name_color;
            }
            var details = node("span", "vc-person-state", person.muted ? "muted" : (person.sharing ? "sharing screen" : "in voice"));
            row.appendChild(dot); row.appendChild(name);
            if (person.roles && person.roles.length) row.appendChild(renderRoleBadges(person.roles));
            row.appendChild(details); box.appendChild(row);
            var knownPeer = pcMap[String(person.user_id)];
            if (knownPeer && shownName) knownPeer.name = shownName;
            if (joined && String(person.user_id) !== selfId) ensurePeer(person);
        });
        if (!online.length) box.appendChild(node("div", "vc-empty", "No one is in voice right now."));
        lastOnline = online;
        var nowMs = Date.now();
        Object.keys(pcMap).forEach(function (peerId) {
            var entry = pcMap[peerId];
            if (online.some(function (person) { return String(person.user_id) === peerId; })) {
                entry.missingSince = 0;
                return;
            }
            // A late heartbeat must not kill a call that is still carrying
            // audio. Only drop someone who stays missing for a while (a real
            // leave sends an explicit hangup and is removed immediately).
            if (!entry.missingSince) entry.missingSince = nowMs;
            var grace = peerIsConnected(entry) ? 25000 : 8000;
            if (nowMs - entry.missingSince >= grace) {
                sendSignal(peerId, "hangup", {});
                removePeer(peerId);
            }
        });
        if (!dockResizeObserver) syncDockSpace();
    }

    function scheduleStatePoll(delay) {
        if (!joined) return;
        if (stateTimer) window.clearTimeout(stateTimer);
        stateTimer = window.setTimeout(function () {
            stateTimer = null;
            pollState();
        }, delay);
    }

    function pollState() {
        if (!joined || statePollInFlight) return;
        if (stateTimer) { window.clearTimeout(stateTimer); stateTimer = null; }
        statePollInFlight = true;
        var generation = voiceGeneration;
        request("GET", "/vc/api/state", null, function (code, data) {
            if (generation !== voiceGeneration) return;
            statePollInFlight = false;
            if (!joined) return;
            if (code !== 200 || !data || !data.ok) {
                statePollFailures += 1;
                if (statePollFailures >= 3) {
                    status(navigator.onLine === false ? "Network offline · reconnecting" : "Voice server unreachable · retrying");
                    if (statePollFailures === 3) recordDiagnosticEvent("Voice server unreachable", "Presence polling has failed three times");
                }
                scheduleStatePoll(Math.min(30000, 5000 * Math.pow(2, Math.min(statePollFailures, 3))));
                return;
            }
            var recoveredStatePolling = statePollFailures >= 3;
            statePollFailures = 0;
            if (recoveredStatePolling) recordDiagnosticEvent("Voice server reachable", "Presence polling recovered");
            if (data.joined === false) reassertPresence();
            renderPeople(data.online || []);
            if (data.muted) status("In voice · muted");
            else if (statusTextIsNotConnected()) status("In voice · microphone on");
            scheduleStatePoll(5000);
        });
    }

    function reassertPresence() {
        if (reassertInFlight || !joined) return;
        reassertInFlight = true;
        recordDiagnosticEvent("Presence reasserted", "Renewing voice membership");
        var generation = voiceGeneration;
        request("POST", "/vc/api/action", encode({csrf: csrf, action: "join", resume: "1"}), function (code, data) {
            reassertInFlight = false;
            if (generation !== voiceGeneration || !joined) return;
            if (code >= 200 && code < 300 && data && data.ok) {
                note("Reconnected to the voice channel.");
                pollSignals();
            }
        });
    }

    function statusTextIsNotConnected() {
        var current = id("vc-status").textContent || "";
        return current.indexOf("offline") >= 0 || current.indexOf("unreachable") >= 0 || current.indexOf("retry") >= 0 || current.indexOf("reconnect") >= 0;
    }

    function attachMicrophoneHandlers(stream) {
        if (!stream) return;
        stream.getAudioTracks().forEach(function (track) {
            track.enabled = !localMuted;
            track.onended = function () {
                if (joined && localStream === stream) window.setTimeout(recoverMicrophone, 900);
            };
        });
    }

    async function recoverMicrophone() {
        if (!joined || micRecoveryInFlight || !navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) return;
        micRecoveryInFlight = true;
        status("Restoring microphone…");
        try {
            var replacement = await acquireMicrophoneWithFallback();
            var nextTrack = replacement.getAudioTracks()[0];
            if (!nextTrack) throw new Error("No microphone was returned by the browser");
            nextTrack.enabled = !localMuted;
            var oldStream = localStream;
            localStream = replacement;
            attachMicrophoneHandlers(replacement);
            var peers = Object.keys(pcMap);
            for (var i = 0; i < peers.length; i++) {
                var entry = pcMap[peers[i]];
                if (!entry || entry.closed) continue;
                var senders = entry.pc.getSenders ? entry.pc.getSenders() : [];
                var audioSender = senders.find ? senders.find(function (sender) {
                    return sender.track && sender.track.kind === "audio";
                }) : null;
                if (audioSender && audioSender.replaceTrack) {
                    await audioSender.replaceTrack(nextTrack);
                } else {
                    entry.pc.addTrack(nextTrack, replacement);
                }
            }
            if (oldStream) oldStream.getTracks().forEach(function (track) { try { track.stop(); } catch (ignore) {} });
            status(localMuted ? "In voice · muted" : "In voice · microphone on");
            note("Microphone restored.");
        } catch (error) {
            note("Microphone recovery failed: " + error.message + ". Check the input device and browser permission.");
        } finally {
            micRecoveryInFlight = false;
        }
    }

    async function joinVoice(isResume) {
        if (joined || joinInProgress) return;
        if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || !RTCPeer) {
            note("Voice chat needs a modern browser with WebRTC and microphone support.");
            return;
        }
        joinInProgress = true;
        try {
            if (isResume) {
                status("Rejoining voice channel…");
                note("Reconnecting to " + roomPath + "…");
            }
            localMuted = false;
            localStream = await acquireMicrophoneWithFallback();
            attachMicrophoneHandlers(localStream);
            refreshAudioDeviceOptions();
            var result = null;
            for (var joinAttempt = 0; joinAttempt < (isResume ? 6 : 1); joinAttempt++) {
                result = await requestAsync("POST", "/vc/api/action",
                                            encode({csrf: csrf, action: "join", resume: isResume ? "1" : "0"}));
                if (result.code >= 200 && result.code < 300) break;
                if (!(result.code === 0 || result.code >= 500)) break;
                await waitFor(500 * Math.pow(2, joinAttempt));
            }
            if (result.code < 200 || result.code >= 300 || !result.data || !result.data.ok) {
                localStream.getTracks().forEach(function (track) { track.stop(); });
                localStream = null;
                note(result.data && result.data.error ? result.data.error : "Unable to join voice.");
                return;
            }
            voiceGeneration += 1;
            joined = true;
            joinedAt = Date.now();
            diagnosticSessionId = newTag() + "_" + Date.now().toString(36);
            diagnosticLastSampleAt = 0;
            recordDiagnosticEvent(isResume ? "Voice session resumed" : "Joined voice", "Microphone permission granted");
            peerLastSignal = {};
            peerRebuilds = {};
            signalFailures = {};
            lastOnline = [];
            // Resuming after a page change keeps the server-side mute state.
            localMuted = isResume ? !!result.data.muted : false;
            localStream.getAudioTracks().forEach(function (track) { track.enabled = !localMuted; });
            statePollFailures = signalPollFailures = 0;
            try { window.sessionStorage.setItem(resumeStorageKey, roomPath); } catch (ignoreSaveRoom) {}
            setButtons();
            status(localMuted ? "In voice · muted" : "In voice · microphone on");
            note("Connected.");
            pollState();
            pollSignals();
            startDiagnosticPolling();
            if (stateTimer) window.clearTimeout(stateTimer);
            if (signalTimer) window.clearTimeout(signalTimer);
            stateTimer = signalTimer = null;
        } catch (error) {
            note("Microphone permission or device error: " + error.message);
            if (localStream) localStream.getTracks().forEach(function (track) { track.stop(); });
            localStream = null;
            if (isResume) {
                try { window.sessionStorage.removeItem(resumeStorageKey); } catch (ignoreFailedResume) {}
            }
        } finally {
            joinInProgress = false;
        }
    }

    function setMuted(muted) {
        localMuted = !!muted;
        if (localStream) localStream.getAudioTracks().forEach(function (track) { track.enabled = !localMuted; });
        postAction(muted ? "mute" : "unmute", function (code, data) {
            if (code >= 200 && code < 300 && data && data.ok) {
                status(muted ? "In voice · muted" : "In voice · microphone on");
                recordDiagnosticEvent(muted ? "Microphone muted" : "Microphone unmuted", "Local microphone track " + (muted ? "disabled" : "enabled"));
                note(muted ? "Microphone muted." : "Microphone live.");
                pollState();
            } else {
                localMuted = !muted;
                if (localStream) localStream.getAudioTracks().forEach(function (track) { track.enabled = !localMuted; });
                note(data && data.error ? data.error : "Unable to update microphone state.");
            }
        });
    }

    function postRecordingChunk(blob) {
        return new Promise(function (resolve) {
            var x = new XMLHttpRequest();
            x.open("POST", withRoom("/vc/record/chunk/" + encodeURIComponent(recordingId)), true);
            x.setRequestHeader("X-Filed-CSRF", csrf);
            x.setRequestHeader("Content-Type", "application/octet-stream");
            x.onreadystatechange = function () {
                if (x.readyState === 4) {
                    if (x.status < 200 || x.status >= 300) note("Screen recording upload failed.");
                    resolve(x.status >= 200 && x.status < 300);
                }
            };
            x.onerror = function () { note("Screen recording connection failed."); resolve(false); };
            x.send(blob);
        });
    }

    function drainRecordingQueue() {
        if (sendingChunk || !recordingId || !recordingQueue.length) {
            if (!sendingChunk && recordingStopping && !recordingQueue.length) finishRecording();
            return;
        }
        sendingChunk = true;
        var blob = recordingQueue.shift();
        postRecordingChunk(blob).then(function (ok) {
            sendingChunk = false;
            if (!ok) recordingQueue = [];
            drainRecordingQueue();
        });
    }

    function finishRecording() {
        if (!recordingId) return;
        var completedId = recordingId;
        recordingId = "";
        recordingStopping = false;
        request("POST", "/vc/record/stop/" + encodeURIComponent(completedId), encode({csrf: csrf}), function (code, data) {
            if (code >= 200 && code < 300 && data && data.ok) {
                var link = node("a", "vc-recording-link", "screenshare.mp4");
                link.href = withRoom(data.recording.url);
                link.target = "_blank";
                id("vc-recording-list").innerHTML = "";
                id("vc-recording-list").appendChild(link);
                note("Screen recording saved in " + roomPath + "/users/" + selfId + "/screenshare.mp4");
            } else note(data && data.error ? data.error : "Unable to finish screen recording.");
        });
    }

    async function startScreenShare() {
        if (!navigator.mediaDevices || !navigator.mediaDevices.getDisplayMedia) {
            note("Screen sharing is not supported by this browser.");
            return;
        }
        try {
            screenStream = await navigator.mediaDevices.getDisplayMedia({video: {frameRate: 15}, audio: true});
            recordingId = "";
            recorder = null;
            recordingQueue = [];
            recordingStopping = false;
            sendingChunk = false;
            id("vc-recording-list").innerHTML = "";

            // Recording is optional. A missing FFmpeg binary or a browser without
            // MediaRecorder must never prevent the actual WebRTC screen share.
            var mimeTypes = ["video/webm;codecs=vp9,opus", "video/webm;codecs=vp8,opus", "video/webm"];
            var selectedMime = "";
            if (window.MediaRecorder && MediaRecorder.isTypeSupported) {
                for (var i = 0; i < mimeTypes.length; i++) {
                    if (MediaRecorder.isTypeSupported(mimeTypes[i])) { selectedMime = mimeTypes[i]; break; }
                }
            }
            if (selectedMime) {
                var start = await new Promise(function (resolve) {
                    request("POST", "/vc/record/start", encode({csrf: csrf}), function (code, data) { resolve({code: code, data: data}); });
                });
                if (start.code >= 200 && start.code < 300 && start.data && start.data.ok && start.data.recording) {
                    recordingId = start.data.recording.id;
                    var liveLink = node("a", "vc-recording-link", "Watch live recording");
                    liveLink.href = withRoom(start.data.recording.url);
                    liveLink.target = "_blank";
                    id("vc-recording-list").appendChild(liveLink);
                    try {
                        recorder = new MediaRecorder(screenStream, {mimeType: selectedMime, videoBitsPerSecond: 1800000});
                        recorder.ondataavailable = function (event) {
                            if (event.data && event.data.size) { recordingQueue.push(event.data); drainRecordingQueue(); }
                        };
                        recorder.onerror = function () { note("Screen recording stopped because the browser reported an error; screen sharing will continue."); };
                        recorder.onstop = function () { recordingStopping = true; drainRecordingQueue(); };
                        recorder.start(1000);
                    } catch (recordError) {
                        var failedRecordingId = recordingId;
                        recordingId = "";
                        recorder = null;
                        if (failedRecordingId) request("POST", "/vc/record/stop/" + encodeURIComponent(failedRecordingId), encode({csrf: csrf}), function () {});
                        note("Recording could not start: " + recordError.message + ". Screen sharing will continue without recording.");
                    }
                } else {
                    note(start.data && start.data.error ? start.data.error + " Screen sharing will continue without recording." : "Recording unavailable. Screen sharing will continue.");
                }
            } else {
                note("Screen sharing is available, but this browser cannot record a WebM stream. Sharing will continue without a recording.");
            }

            screenStream.getTracks().forEach(function (track) {
                track.onended = stopScreenShare;
                Object.keys(pcMap).forEach(function (peerId) {
                    try { pcMap[peerId].pc.addTrack(track, screenStream); } catch (ignore) {}
                });
            });
            postAction("sharing");
            recordDiagnosticEvent("Screen sharing started", screenStream.getVideoTracks().length + " video track(s)");
            setButtons();
            if (recordingId) {
                note("Screen sharing is live. Recording.");
            } else {
                note("Screen sharing is live. Recording is unavailable, but other people can still see your screen.");
            }
        } catch (error) {
            note("Screen sharing was not started: " + error.message);
            if (screenStream) screenStream.getTracks().forEach(function (track) { track.stop(); });
            screenStream = null;
            setButtons();
        }
    }

    function stopScreenShare() {
        if (!screenStream) return;
        var oldStream = screenStream;
        screenStream = null;
        oldStream.getTracks().forEach(function (track) { try { track.stop(); } catch (ignore) {} });
        Object.keys(pcMap).forEach(function (peerId) {
            var pc = pcMap[peerId].pc;
            pc.getSenders().forEach(function (sender) {
                if (sender.track && oldStream.getTracks().indexOf(sender.track) >= 0) {
                    try { pc.removeTrack(sender); } catch (ignore) {}
                }
            });
        });
        postAction("not-sharing");
        recordDiagnosticEvent("Screen sharing stopped", "Local display tracks stopped");
        if (recorder && recorder.state !== "inactive") {
            recordingStopping = true;
            recorder.stop();
        } else if (recordingId) {
            recordingStopping = true;
            drainRecordingQueue();
        }
        recorder = null;
        setButtons();
        note("Screen sharing stopped.");
    }

    function leaveVoice() {
        if (!joined) return;
        recordDiagnosticEvent("Left voice", "Session duration " + formatCallDuration(Date.now() - joinedAt));
        stopDiagnosticPolling();
        joinedAt = 0;
        diagnosticSessionId = "";
        voiceGeneration += 1;
        try { window.sessionStorage.removeItem(resumeStorageKey); } catch (ignoreClearRoom) {}
        if (screenStream) stopScreenShare();
        Object.keys(pcMap).forEach(function (peerId) {
            sendSignal(peerId, "hangup", {});
            removePeer(peerId);
        });
        if (stateTimer) window.clearTimeout(stateTimer);
        if (signalTimer) window.clearTimeout(signalTimer);
        stateTimer = signalTimer = null;
        if (localStream) localStream.getTracks().forEach(function (track) { track.stop(); });
        localStream = null;
        joined = false;
        signalPollInFlight = false;
        statePollInFlight = false;
        signalQueue = Promise.resolve();
        signalOutQueues = {};
        peerLastSignal = {};
        peerRebuilds = {};
        lastOnline = [];
        postAction("leave");
        id("vc-people-list").innerHTML = "";
        id("vc-screens").innerHTML = "";
        id("vc-audio").innerHTML = "";
        setButtons();
        status("Not connected");
        note("You left the voice channel.");
        if (persistentDockActive) {
            app.className = (" " + app.className + " ").replace(" vc-persistent-dock-active ", " ").replace(/^\s+|\s+$/g, "");
            if (document.body) {
                document.body.className = (" " + document.body.className + " ").replace(" vc-dock-open ", " ").replace(/^\s+|\s+$/g, "");
            }
            if (persistentDock || dockPromoted) app.style.display = "none";
            persistentDockActive = false;
            syncDockSpace();
        }
    }

    id("vc-join").onclick = function () { joinVoice(false); };
    id("vc-leave").onclick = leaveVoice;
    id("vc-mute").onclick = function () { setMuted(true); };
    id("vc-unmute").onclick = function () { setMuted(false); };
    id("vc-share").onclick = startScreenShare;
    id("vc-stop-share").onclick = stopScreenShare;
    if (id("vc-input-device")) id("vc-input-device").onchange = function () {
        chooseInputDevice(id("vc-input-device").value);
    };
    if (id("vc-output-device")) id("vc-output-device").onchange = function () {
        chooseOutputDevice(id("vc-output-device").value);
    };
    if (id("vc-output-pick")) id("vc-output-pick").onclick = openOutputDevicePicker;
    refreshAudioDeviceOptions();
    window.addEventListener("online", function () {
        recordDiagnosticEvent("Network online", "Browser reported network connectivity restored");
        if (!joined) return;
        status("Network restored · reconnecting voice");
        pollState();
        pollSignals();
        Object.keys(pcMap).forEach(function (peerId) {
            var entry = pcMap[peerId];
            if (entry && !peerIsConnected(entry)) scheduleIceRecovery(peerId, entry, true);
        });
    });
    window.addEventListener("offline", function () {
        recordDiagnosticEvent("Network offline", "Browser reported network connectivity lost");
        if (joined) status("Network offline · reconnecting automatically");
    });
    document.addEventListener("visibilitychange", function () {
        if (!joined || document.visibilityState !== "visible") return;
        pollState();
        pollSignals();
        Object.keys(pcMap).forEach(function (peerId) {
            var entry = pcMap[peerId];
            if (entry && !peerIsConnected(entry) &&
                (entry.pc.iceConnectionState === "disconnected" || entry.pc.iceConnectionState === "failed")) {
                scheduleIceRecovery(peerId, entry, true);
            }
        });
    });
    window.addEventListener("pageshow", function (event) {
        exiting = false;
        if (event && event.persisted && joined) { restoreAfterBackForward(); return; }
        if (joined) { pollState(); pollSignals(); }
    });
    var networkInfo = navigator.connection || navigator.mozConnection || navigator.webkitConnection;
    if (networkInfo && networkInfo.addEventListener) {
        networkInfo.addEventListener("change", function () {
            recordDiagnosticEvent("Network estimate changed", currentNetworkDescription());
        });
    }
    if (navigator.mediaDevices && navigator.mediaDevices.addEventListener) {
        navigator.mediaDevices.addEventListener("devicechange", function () {
            recordDiagnosticEvent("Audio devices changed", "Browser device list changed");
            refreshAudioDeviceOptions();
            if (joined && localStream && localStream.getAudioTracks().every(function (track) { return track.readyState !== "live"; })) {
                recoverMicrophone();
            }
        });
    }

    window.addEventListener("beforeunload", function () { pageExit(); });
    // iOS Safari and bfcache often skip beforeunload; pagehide is reliable.
    window.addEventListener("pagehide", function () { pageExit(); });
    function pageExit() {
        if (exiting) return;
        exiting = true;
        try {
            if (joined) {
                // A normal page change is not a leave action. The next page
                // restores this tab's room and reconnects the microphone.
                try { window.sessionStorage.setItem(resumeStorageKey, roomPath); } catch (ignoreSaveRoomOnUnload) {}
                if (navigator.sendBeacon) {
                    Object.keys(pcMap).forEach(function (peerId) {
                        var handoff = new Blob([encode({csrf: csrf, to: peerId, kind: "hangup",
                            data: JSON.stringify({tag: pcMap[peerId].tag, peerTag: pcMap[peerId].remoteTag || ""})})],
                            {type: "application/x-www-form-urlencoded"});
                        navigator.sendBeacon(withRoom("/vc/api/signal"), handoff);
                    });
                }
            } else {
                try { window.sessionStorage.removeItem(resumeStorageKey); } catch (ignoreRemoveRoomOnUnload) {}
            }
            if (screenStream) screenStream.getTracks().forEach(function (track) { track.stop(); });
            if (localStream) localStream.getTracks().forEach(function (track) { track.stop(); });
            if (navigator.sendBeacon && recordingId) {
                var stopData = new Blob([encode({csrf: csrf})], {type: "application/x-www-form-urlencoded"});
                navigator.sendBeacon(withRoom("/vc/record/stop/" + encodeURIComponent(recordingId)), stopData);
            }
        } catch (ignore) {}
    }
    function restoreAfterBackForward() {
        // The page came back from the back/forward cache with its microphone
        // stopped and its connections dead: rebuild everything as a resume.
        voiceGeneration += 1;
        Object.keys(pcMap).forEach(function (peerId) { removePeer(peerId); });
        if (stateTimer) window.clearTimeout(stateTimer);
        if (signalTimer) window.clearTimeout(signalTimer);
        stateTimer = signalTimer = null;
        if (screenStream) screenStream.getTracks().forEach(function (track) { try { track.stop(); } catch (ignore) {} });
        screenStream = null;
        if (localStream) localStream.getTracks().forEach(function (track) { try { track.stop(); } catch (ignore) {} });
        localStream = null;
        joined = false;
        signalPollInFlight = statePollInFlight = false;
        signalQueue = Promise.resolve();
        signalOutQueues = {};
        setButtons();
        joinVoice(true);
    }
    setButtons();
    if (resumeRoom) {
        window.setTimeout(function () {
            if (!joined) joinVoice(true);
        }, 180);
    }
}());

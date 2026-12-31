(function () {
    var app = document.getElementById("chat-app");
    if (!app) { return; }
    var requestedChatPath = app.getAttribute("data-chat-path") || "chat/chat.txt";
    var previousInstance = window.__filedChatInstance || null;
    var initializedForPath = app.getAttribute("data-filed-chat-initialized-path") || "";
    var alreadyInitialized = app.getAttribute("data-filed-chat-initialized") === "1" &&
        initializedForPath === requestedChatPath;

    /* A ChatFile panel can be replaced while this script's timers are still
       alive. Stop the previous instance before binding the new panel. A guard
       stored only on the old element is insufficient: its poll callbacks use
       document-level lookups and could otherwise write into the new DM. */
    if (previousInstance && (previousInstance.app !== app || previousInstance.path !== requestedChatPath)) {
        if (typeof previousInstance.stop === "function") previousInstance.stop();
    }
    if (alreadyInitialized && (!previousInstance || previousInstance.app === app)) { return; }

    app.setAttribute("data-filed-chat-initialized", "1");
    app.setAttribute("data-filed-chat-initialized-path", requestedChatPath);
    var csrf = app.getAttribute("data-csrf") || "";
    var chatPath = requestedChatPath;
    var soundAutoplayEnabled = app.getAttribute("data-sound-autoplay") !== "0";
    var seenMessageIds = Object.create(null);
    var initialChatLoadComplete = false;
    var lastAutoSoundAt = 0;
    var lastId = 0;
    var oldestId = 0;
    var chatCursor = null;
    var olderLoading = false;
    var olderHasMore = false;
    var historyObserver = null;
    var historyTouchY = null;
    var customEmoji = {};
    var polling = false;
    var manualChatScrollRevision = 0;
    var renderingChatMessagesStickToBottom = null;
    var pollRefreshQueued = false;
    var replyTarget = null;
    var messagesById = Object.create(null);
    /* Poll cursors can be invalidated when a transcript is atomically rewritten.
       The server then replays a recent tail; track rendered IDs separately from
       notification IDs so the replay never duplicates visible messages. */
    var renderedMessageIds = Object.create(null);
    var onlineUsers = [];
    var mentionableUsers = [];
    var chatTypingActive = false;
    var chatTypingPendingState = null;
    var chatTypingRequestBusy = false;
    var chatTypingLastSignal = 0;
    var chatTypingIdleTimer = null;
    var chatTypingHeartbeatTimer = null;
    var chatPollTimer = null;
    var chatInstanceStopped = false;
    var chatInstance = null;
    function stopChatInstance() {
        if (chatInstanceStopped) return;
        chatInstanceStopped = true;
        if (chatPollTimer) { window.clearInterval(chatPollTimer); chatPollTimer = null; }
        if (chatTypingHeartbeatTimer) { window.clearInterval(chatTypingHeartbeatTimer); chatTypingHeartbeatTimer = null; }
        if (chatTypingIdleTimer) { window.clearTimeout(chatTypingIdleTimer); chatTypingIdleTimer = null; }
        if (historyObserver) { historyObserver.disconnect(); historyObserver = null; }
    }
    function isCurrentChatInstance() {
        return !chatInstanceStopped &&
            document.getElementById("chat-app") === app &&
            (app.getAttribute("data-chat-path") || "chat/chat.txt") === chatPath &&
            window.__filedChatInstance === chatInstance;
    }
    chatInstance = {app: app, path: chatPath, stop: stopChatInstance};
    window.__filedChatInstance = chatInstance;
    var currentChatUsername = String(app.getAttribute("data-chat-user") || "").toLowerCase();
    var listeningByUser = {};
    function isHaxCatUsername(username) {
        return String(username || "").trim().toLowerCase() === "haxcat";
    }
    /* Golden usernames: "champion" is the arcade's best player (earned, moves automatically);
       "shiny" is handed out by hand.  The server decides, the client only draws it. */
    function goldKind(entity) {
        var kind = entity && entity.gold;
        return kind === "champion" || kind === "shiny" ? kind : "";
    }
    function goldNameClass(kind) {
        return "chat-gold-name gold-name gold-name-" + kind;
    }
    function setGoldText(node, text, kind) {
        if (!node) return;
        if (kind) {
            node.setAttribute("data-gold-text", String(text || ""));
            /* Gold replaces the Root pink: drop its inline fallback colours (call order: after setRootNameGlowText). */
            setRootNameGlowText(node, "", false);
        } else node.removeAttribute("data-gold-text");
    }
    function setRootNameGlowText(node, text, isRootName) {
        if (!node) return;
        if (isRootName) {
            node.setAttribute("data-glow-text", String(text || ""));
            /* Keep the real glyphs visible even when a site's custom CSS or a
               browser's background-clip implementation breaks the shimmer. */
            if (node.style && typeof node.style.setProperty === "function") {
                node.style.setProperty("color", "#f07cba", "important");
                node.style.setProperty("-webkit-text-fill-color", "#f07cba", "important");
                node.style.setProperty("visibility", "visible", "important");
                node.style.setProperty("opacity", "1", "important");
            } else if (node.style) {
                node.style.color = "#f07cba";
                node.style.webkitTextFillColor = "#f07cba";
                node.style.visibility = "visible";
                node.style.opacity = "1";
            }
        } else {
            node.removeAttribute("data-glow-text");
            if (node.style && typeof node.style.removeProperty === "function") {
                node.style.removeProperty("color");
                node.style.removeProperty("-webkit-text-fill-color");
                node.style.removeProperty("visibility");
                node.style.removeProperty("opacity");
            }
        }
    }
    var youtubePreviewCache = {};
    var youtubePreviewPending = {};
    var filePathLookupCache = {};
    var filePathLookupPending = {};
    var messageSoundStorageKey = "filed-chat-message-sound.v1:" + (currentChatUsername || "account");
    var messageSoundEnabled = true;
    try {
        var savedMessageSound = window.localStorage.getItem(messageSoundStorageKey);
        if (savedMessageSound === "0") messageSoundEnabled = false;
    } catch (ignoreMessageSoundStorage) {}
    var messageSoundContext = null;
    var customMessageSoundUrl = "";
    var customPingSoundUrl = "";
    var pingSoundPending = false;
    window.FiledPingedMessages = window.FiledPingedMessages || {};
    (function loadCustomNotificationSounds() {
        try {
            var soundRequest = new XMLHttpRequest();
            soundRequest.open("GET", "/chat/notification-sounds", true);
            soundRequest.onreadystatechange = function () {
                if (soundRequest.readyState !== 4 || soundRequest.status !== 200) return;
                try {
                    var soundData = JSON.parse(soundRequest.responseText);
                    customMessageSoundUrl = String(soundData.message_url || "");
                    customPingSoundUrl = String(soundData.ping_url || "");
                } catch (ignoreSoundConfig) {}
            };
            soundRequest.send(null);
        } catch (ignoreSoundRequest) {}
    }());
    function messageMentionsMe(message) {
        if (!currentChatUsername) return false;
        var escaped = currentChatUsername.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        var pattern = new RegExp("(^|[^A-Za-z0-9_])@(" + escaped + "|all|everyone)(?![A-Za-z0-9_])", "i");
        return pattern.test(String(message.body || ""));
    }
    function playCustomNotificationSound(url, fallbackToChime) {
        if (!url || typeof window.Audio !== "function") return false;
        try {
            var custom = new Audio(url);
            custom.volume = 0.6;
            var result = custom.play();
            if (result && result.catch) result.catch(function () { if (fallbackToChime) playLegacyNotificationSound(); });
            window.setTimeout(function () { try { custom.pause(); } catch (ignorePause) {} }, 6000);
            return true;
        } catch (ignoreCustomSound) { return false; }
    }
    var mentionMatches = [];
    var mentionContextValue = null;
    var mentionActiveIndex = 0;
    var pathMatches = [];
    var pathSuggestionContextValue = null;
    var pathSuggestionQuery = null;
    var pathSuggestionDismissedQuery = null;
    var pathActiveIndex = 0;
    var pathSuggestionRequest = null;
    var pathSuggestionTimer = null;
    var pathSuggestionSequence = 0;
    var builtins = window.FILED_EMOJI_LIBRARY || [];
    var builtinEmojiShortcodes = {};
    for (var builtinIndex = 0; builtinIndex < builtins.length; builtinIndex++) {
        var builtinItem = builtins[builtinIndex];
        var builtinCode = String(builtinItem[1] || "").toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
        if (builtinCode && !builtinEmojiShortcodes[builtinCode]) builtinEmojiShortcodes[builtinCode] = builtinItem[0];
    }
    var builtinEmojiAliases = {
        cry:"😢", sob:"😭", joy:"😂", laugh:"😆", rofl:"🤣", smile:"😀", grin:"😁", grinning:"😀",
        wink:"😉", blush:"😊", heart:"❤️", red_heart:"❤️", heart_eyes:"😍", broken_heart:"💔",
        thinking:"🤔", think:"🤔", thinking_face:"🤔", shrug:"🤷", idk:"🤷", thumbsup:"👍", thumbs_up:"👍",
        "+1":"👍", thumbsdown:"👎", thumbs_down:"👎", fire:"🔥", "100":"💯", tada:"🎉", party:"🥳",
        poop:"💩", skull:"💀", eyes:"👀", wave:"👋", clap:"👏", pray:"🙏", rocket:"🚀", ok:"👌",
        sunglasses:"😎", cool:"😎", sweat_smile:"😅", facepalm:"🤦", face_palm:"🤦", pleading_face:"🥺",
        melting_face:"🫠", upside_down:"🙃", upside_down_face:"🙃", neutral_face:"😐", angry:"😠", rage:"😡",
        scream:"😱", fearful:"😨", sparkles:"✨", star:"⭐", check:"✅", x:"❌"
    };
    for (var aliasKey in builtinEmojiAliases) if (Object.prototype.hasOwnProperty.call(builtinEmojiAliases, aliasKey)) builtinEmojiShortcodes[aliasKey] = builtinEmojiAliases[aliasKey];
    function byId(id) { return document.getElementById(id); }
    function xhr(method, url, body, done) {
        if (url.indexOf("/chat/api") === 0 && url.indexOf("path=") < 0) {
            url += (url.indexOf("?") >= 0 ? "&" : "?") + "path=" + encodeURIComponent(chatPath);
        }
        if (method === "POST" && typeof body === "string" &&
                (url === "/chat/send" || url === "/chat/react" || url === "/chat/attach-server-file")) {
            body += (body ? "&" : "") + (url === "/chat/attach-server-file" ? "chat_path=" : "path=") + encodeURIComponent(chatPath);
        }
        var request = new XMLHttpRequest(); request.open(method, url, true);
        if (method === "POST") {
            request.setRequestHeader("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8");
            request.setRequestHeader("X-Filed-CSRF", csrf);
        }
        request.onreadystatechange = function () {
            if (request.readyState === 4 && done) {
                if (!isCurrentChatInstance()) return;
                var data = null; try { data = JSON.parse(request.responseText); } catch (ignore) {}
                done(request.status, data, request.responseText);
            }
        };
        request.onerror = function () {
            if (done && isCurrentChatInstance()) { done(0, null, "Connection failed"); }
        };
        request.send(body || null); return request;
    }
    function encode(fields) {
        var parts = [], key;
        for (key in fields) if (Object.prototype.hasOwnProperty.call(fields, key)) parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(fields[key]));
        return parts.join("&");
    }
    var profileRequestNumber = 0;
    function closeUserProfile() {
        var overlay = byId("chat-profile-overlay");
        if (overlay) overlay.style.display = "none";
    }
    function openUserProfile(userId) {
        var id = parseInt(userId, 10), overlay = byId("chat-profile-overlay");
        if (!id || id < 1 || !overlay) return;
        var requestNumber = ++profileRequestNumber;
        var title = byId("chat-profile-name"), about = byId("chat-profile-aboutme");
        var rolesNode = byId("chat-profile-roles"), card = overlay.querySelector ? overlay.querySelector(".chat-profile-card") : null;
        if (title) { title.textContent = "Loading profile..."; title.className = "chat-profile-title"; title.style.color = ""; title.removeAttribute("data-glow-text"); }
        if (about) about.textContent = "Loading About Me...";
        var sonaWrap = byId("chat-profile-sona-wrap"), sonaImg = byId("chat-profile-sona");
        if (sonaWrap) sonaWrap.style.display = "none";
        if (sonaImg) sonaImg.removeAttribute("src");
        if (rolesNode) while (rolesNode.firstChild) rolesNode.removeChild(rolesNode.firstChild);
        if (card) card.className = "chat-profile-card";
        overlay.style.display = "flex";
        xhr("GET", "/chat/profile?id=" + encodeURIComponent(id), null, function (code, data) {
            if (requestNumber !== profileRequestNumber || overlay.style.display === "none") return;
            if (code >= 200 && code < 300 && data && data.ok && data.profile) {
                var profile = data.profile, name = String(profile.name || "User profile");
                if (title) {
                    title.textContent = name;
                    var isHaxCat = isHaxCatUsername(profile.username);
                    var profileGold = goldKind(profile);
                    title.className = "chat-profile-title" + (profileGold ? " " + goldNameClass(profileGold) : (isHaxCat ? " chat-haxcat-name" : (profile.is_root && !profile.name_color_override ? " chat-root-name" : "")));
                    setRootNameGlowText(title, name, !isHaxCat && profile.is_root && !profile.name_color_override);
                    setGoldText(title, name, profileGold);
                    if (!profileGold && !isHaxCat && (!profile.is_root || profile.name_color_override)) {
                        if (/^#[0-9a-f]{6}$/i.test(profile.name_color || "")) title.style.color = profile.name_color;
                    }
                }
                if (card && profile.is_site_owner) card.className += " chat-profile-owner";
                if (about) renderAboutMe(about, profile.about_me || "This user hasn't added an About Me file.");
                if (sonaImg && sonaWrap && /^\/chat\/sona\?id=\d+&v=\d+$/.test(profile.sona_url || "")) {
                    sonaImg.setAttribute("alt", name + "'s sona");
                    sonaImg.setAttribute("src", profile.sona_url);
                    sonaWrap.style.display = "block";
                }
                if (rolesNode) {
                    var roles = profile.roles || [];
                    if (roles.length) rolesNode.appendChild(renderRoleList(roles, false));
                }
            } else {
                if (title) title.textContent = "User profile";
                if (about) about.textContent = "Unable to load this profile.";
            }
        });
    }
    var profileCloseButton = byId("chat-profile-close");
    if (profileCloseButton) profileCloseButton.onclick = closeUserProfile;
    var profileOverlay = byId("chat-profile-overlay");
    if (profileOverlay) profileOverlay.onclick = function (event) {
        if (event && event.target === profileOverlay) closeUserProfile();
    };
    function setSongText(node, value) {
        if (!node) return;
        value = String(value === undefined || value === null ? "" : value);
        /* textContent is fast in current browsers; innerText covers older IE/WebKit. */
        if (typeof node.textContent !== "undefined") node.textContent = value;
        else node.innerText = value;
    }
    function stopSongEvent(event) {
        if (!event) return;
        if (event.stopPropagation) event.stopPropagation();
        else event.cancelBubble = true;
    }
    function songKeyIs(event, name, code) {
        if (!event) return false;
        if (event.key === name || (name === " " && event.key === "Spacebar")) return true;
        return (event.keyCode || event.which || 0) === code;
    }
    function closeListeningSong() {
        var overlay = byId("chat-song-overlay");
        if (overlay) overlay.style.display = "none";
    }
    function openListeningSong(song, listenerName) {
        var overlay = byId("chat-song-overlay");
        if (!overlay) return;
        if (typeof song === "string") song = {title: song};
        song = song || {};
        closeUserProfile();
        var title = byId("chat-song-title");
        var byline = byId("chat-song-byline");
        var album = byId("chat-song-album-name");
        var year = byId("chat-song-year");
        var genre = byId("chat-song-genre");
        var location = byId("chat-song-location");
        var cover = byId("chat-song-cover");
        var listen = byId("chat-song-listen");
        var openAlbum = byId("chat-song-open-album");
        var unavailable = byId("chat-song-unavailable");
        var songCard = overlay.querySelector ? overlay.querySelector(".chat-song-card") : null;
        setSongText(title, song.title || "Unknown song");
        if (byline) {
            var pieces = [];
            if (song.artist || song.albumartist) pieces.push("by " + (song.artist || song.albumartist));
            if (listenerName) pieces.push("listened to by " + listenerName);
            setSongText(byline, pieces.join(" · "));
        }
        setSongText(album, song.album || "Unknown album");
        setSongText(year, song.year ? String(song.year) : "—");
        setSongText(genre, song.genre || "—");
        setSongText(location, song.location || song.path || "Location unavailable");
        if (cover) {
            if (song.cover_url && song.cover_url.charAt(0) === "/" && song.cover_url.charAt(1) !== "/") {
                cover.src = song.cover_url;
                cover.style.display = "";
                if (songCard) songCard.className = "chat-profile-card chat-song-card has-cover";
            } else {
                cover.removeAttribute("src");
                cover.style.display = "none";
                if (songCard) songCard.className = "chat-profile-card chat-song-card";
            }
        }
        if (listen) {
            if (song.listen_url && song.listen_url.charAt(0) === "/" && song.listen_url.charAt(1) !== "/") {
                listen.href = song.listen_url;
                listen.style.display = "";
            } else {
                listen.removeAttribute("href");
                listen.style.display = "none";
            }
        }
        if (openAlbum) {
            if (song.album_url && song.album_url.charAt(0) === "/" && song.album_url.charAt(1) !== "/") {
                openAlbum.href = song.album_url;
                openAlbum.style.display = "";
            } else {
                openAlbum.removeAttribute("href");
                openAlbum.style.display = "none";
            }
        }
        if (unavailable) unavailable.style.display = (listen && listen.style.display === "none" && openAlbum && openAlbum.style.display === "none") ? "" : "none";
        /* Let CSS choose flex when supported; old browsers fall back to a normal block overlay. */
        overlay.style.display = "";
        var close = byId("chat-song-close");
        if (close && close.focus) close.focus();
    }
    var songCloseButton = byId("chat-song-close");
    if (songCloseButton) songCloseButton.onclick = closeListeningSong;
    var songOverlay = byId("chat-song-overlay");
    if (songOverlay) songOverlay.onclick = function (event) {
        event = event || window.event;
        var target = event && (event.target || event.srcElement);
        if (target === songOverlay) closeListeningSong();
    };
    document.addEventListener("keydown", function (event) {
        event = event || window.event;
        if (songKeyIs(event, "Escape", 27)) closeListeningSong();
    });
    // Utility panels share one anchored surface so they never stack into clipped mini-windows.
    var chatUtilityPanelIds = ["chat-emoji-picker", "chat-server-picker", "chat-sound-picker", "chat-meme-picker", "chat-online", "chat-upload-search"];
    function syncChatUtilityDock() {
        var area = app.querySelector ? app.querySelector(".chat-action-area") : null;
        if (!area) return;
        var open = false, i, panel, classes = " " + area.className + " ";
        var toggleIds = {
            "chat-emoji-picker": "chat-emoji-toggle",
            "chat-server-picker": "chat-server-file-open",
            "chat-sound-picker": "chat-sound-toggle",
            "chat-meme-picker": "chat-meme-toggle",
            "chat-online": "chat-online-toggle",
            "chat-upload-search": "chat-search-toggle"
        };
        for (i = 0; i < chatUtilityPanelIds.length; i++) {
            panel = byId(chatUtilityPanelIds[i]);
            var toggle = byId(toggleIds[chatUtilityPanelIds[i]]);
            var visible = !!panel && panel.style.display === "block";
            if (toggle) toggle.setAttribute("aria-expanded", visible ? "true" : "false");
            if (visible) open = true;
        }
        if (open && classes.indexOf(" chat-utility-open ") < 0) {
            area.className += " chat-utility-open";
        } else if (!open && classes.indexOf(" chat-utility-open ") >= 0) {
            area.className = classes.replace(" chat-utility-open ", " ").replace(/^\s+|\s+$/g, "");
        }
    }
    var chatMemePanel = byId("chat-meme-picker");
    var chatMemePlaceholder = null;
    var chatMemeOriginalParent = chatMemePanel ? chatMemePanel.parentNode : null;
    function mountChatMemeFullscreen() {
        if (!chatMemePanel || !document.body) return;
        if (!chatMemePlaceholder && chatMemeOriginalParent) {
            chatMemePlaceholder = document.createComment("Filed Meme creator panel position");
            chatMemeOriginalParent.insertBefore(chatMemePlaceholder, chatMemePanel);
        }
        if (chatMemePanel.parentNode !== document.body) document.body.appendChild(chatMemePanel);
        if (chatMemePanel.classList) chatMemePanel.classList.add("chat-meme-fullscreen");
        else chatMemePanel.className += " chat-meme-fullscreen";
        if (document.body.classList) document.body.classList.add("filed-meme-fullscreen-open");
        else if ((" " + document.body.className + " ").indexOf(" filed-meme-fullscreen-open ") < 0) document.body.className += " filed-meme-fullscreen-open";
    }
    function unmountChatMemeFullscreen() {
        if (!chatMemePanel) return;
        if (chatMemePanel.classList) chatMemePanel.classList.remove("chat-meme-fullscreen");
        else chatMemePanel.className = chatMemePanel.className.replace(/\bchat-meme-fullscreen\b/g, "").replace(/\s+/g, " ").trim();
        if (chatMemePlaceholder && chatMemePlaceholder.parentNode) {
            chatMemePlaceholder.parentNode.insertBefore(chatMemePanel, chatMemePlaceholder);
            chatMemePlaceholder.parentNode.removeChild(chatMemePlaceholder);
        } else if (chatMemeOriginalParent && chatMemePanel.parentNode !== chatMemeOriginalParent) {
            chatMemeOriginalParent.appendChild(chatMemePanel);
        }
        chatMemePlaceholder = null;
        if (document.body.classList) document.body.classList.remove("filed-meme-fullscreen-open");
        else document.body.className = document.body.className.replace(/\bfiled-meme-fullscreen-open\b/g, "").replace(/\s+/g, " ").trim();
    }
    function closeChatUtilityPanels() {
        var i, panel;
        for (i = 0; i < chatUtilityPanelIds.length; i++) {
            panel = byId(chatUtilityPanelIds[i]);
            if (panel) panel.style.display = "none";
        }
        unmountChatMemeFullscreen();
        syncChatUtilityDock();
    }
    function openChatUtilityPanel(id) {
        closeChatUtilityPanels();
        var panel = byId(id);
        if (panel) panel.style.display = "block";
        if (id === "chat-meme-picker") mountChatMemeFullscreen();
        syncChatUtilityDock();
        return panel;
    }
    function closeChatUtilityPanel(id) {
        var panel = byId(id);
        if (panel) panel.style.display = "none";
        if (id === "chat-meme-picker") unmountChatMemeFullscreen();
        syncChatUtilityDock();
    }
    function toggleChatUtilityPanel(id) {
        var panel = byId(id), shouldOpen = !!panel && panel.style.display !== "block";
        closeChatUtilityPanels();
        if (shouldOpen) {
            panel.style.display = "block";
            if (id === "chat-meme-picker") mountChatMemeFullscreen();
        }
        syncChatUtilityDock();
        return shouldOpen;
    }
    function elementInside(parent, target) {
        while (target) {
            if (target === parent) return true;
            target = target.parentNode;
        }
        return false;
    }
    function eventPathContains(event, node) {
        if (!event || !node || typeof event.composedPath !== "function") return false;
        try { return event.composedPath().indexOf(node) >= 0; } catch (ignoreEventPath) { return false; }
    }
    function clickIsInsidePanel(panel, event, target) {
        if (!panel) return false;
        if (elementInside(panel, target)) return true;
        if (panel.contains && target && panel.contains(target)) return true;
        return eventPathContains(event, panel);
    }
    function clickedOnUtilityTrigger(target) {
        var ids = ["chat-server-file-open", "chat-sound-toggle", "chat-emoji-toggle", "chat-meme-toggle",
                   "chat-online-toggle", "chat-search-toggle"];
        var i, trigger;
        for (i = 0; i < ids.length; i++) {
            trigger = byId(ids[i]);
            if (trigger && elementInside(trigger, target)) return true;
        }
        var current = target;
        while (current) {
            var className = typeof current.className === "string" ? " " + current.className + " " : " ";
            if (className.indexOf(" chat-message-react ") >= 0) return true;
            current = current.parentNode;
        }
        return false;
    }
    // Utility trays close when the click lands elsewhere in the chat or page.
    if (document.addEventListener) {
        document.addEventListener("click", function (event) {
            event = event || window.event;
            var target = event.target || event.srcElement;
            var i, panel, open = false;
            for (i = 0; i < chatUtilityPanelIds.length; i++) {
                panel = byId(chatUtilityPanelIds[i]);
                if (!panel || panel.style.display !== "block") continue;
                open = true;
                if (clickIsInsidePanel(panel, event, target)) return;
            }
            if (open && !clickedOnUtilityTrigger(target)) closeChatUtilityPanels();
        }, false);
        document.addEventListener("keydown", function (event) {
            event = event || window.event;
            if (event.key === "Escape" || event.keyCode === 27) { closeChatUtilityPanels(); closeUserProfile(); }
        }, false);
    }
    function messageAudioContext() {
        if (messageSoundContext) return messageSoundContext;
        var AudioContextConstructor = window.AudioContext || window.webkitAudioContext;
        if (!AudioContextConstructor) return null;
        try { messageSoundContext = new AudioContextConstructor(); }
        catch (ignoreMessageAudioContext) { messageSoundContext = null; }
        return messageSoundContext;
    }
    function unlockMessageSound() {
        if (!messageSoundEnabled) return;
        var context = messageAudioContext();
        if (!context || context.state !== "suspended" || !context.resume) return;
        try {
            var resumeResult = context.resume();
            if (resumeResult && resumeResult.catch) resumeResult.catch(function () {});
        } catch (ignoreResumeMessageSound) {}
    }
    function playMessageNotificationSound() {
        if (!messageSoundEnabled) return;
        var usePing = pingSoundPending;
        pingSoundPending = false;
        if (usePing && customPingSoundUrl && playCustomNotificationSound(customPingSoundUrl, true)) return;
        if (customMessageSoundUrl && playCustomNotificationSound(customMessageSoundUrl, true)) return;
        var context = messageAudioContext();
        if (!context) { playLegacyNotificationSound(); return; }
        function playChime() {
            if (!messageSoundEnabled || context.state !== "running") return;
            if (!context.createOscillator || !context.createGain) { playLegacyNotificationSound(); return; }
            var startAt = context.currentTime + 0.015;
            var notes = [{frequency: 740, offset: 0, duration: 0.12},
                         {frequency: 988, offset: 0.105, duration: 0.16}];
            try {
                for (var i = 0; i < notes.length; i++) {
                    var note = notes[i], oscillator = context.createOscillator();
                    var volume = context.createGain(), noteStart = startAt + note.offset;
                    oscillator.type = "sine";
                    oscillator.frequency.setValueAtTime(note.frequency, noteStart);
                    volume.gain.setValueAtTime(0.0001, noteStart);
                    volume.gain.exponentialRampToValueAtTime(0.075, noteStart + 0.014);
                    volume.gain.exponentialRampToValueAtTime(0.0001, noteStart + note.duration);
                    oscillator.connect(volume); volume.connect(context.destination);
                    oscillator.start(noteStart);
                    oscillator.stop(noteStart + note.duration + 0.025);
                }
            } catch (ignoreWebAudioPlayback) { playLegacyNotificationSound(); }
        }
        if (context.state === "running") { playChime(); return; }
        if (context.state === "suspended" && context.resume) {
            try {
                var resumeResult = context.resume();
                if (resumeResult && resumeResult.then) resumeResult.then(playChime).catch(function () { playLegacyNotificationSound(); });
            } catch (ignorePlayResume) { playLegacyNotificationSound(); }
        } else { playLegacyNotificationSound(); }
    }
    function playLegacyNotificationSound() {
        if (!messageSoundEnabled || typeof window.Audio !== "function") return;
        try {
            var fallbackChime = new Audio("/assets/chat-notification.wav");
            fallbackChime.volume = 0.22;
            var result = fallbackChime.play();
            if (result && result.catch) result.catch(function () {});
        } catch (ignoreLegacyChime) {}
    }
    function syncMessageSoundButton() {
        var button = byId("chat-message-sound-toggle");
        if (!button) return;
        button.textContent = messageSoundEnabled ? "Message sound: on" : "Message sound: off";
        button.setAttribute("aria-pressed", messageSoundEnabled ? "true" : "false");
        button.setAttribute("aria-label", messageSoundEnabled ? "Mute incoming message sound" : "Enable incoming message sound");
    }
    var messageSoundToggle = byId("chat-message-sound-toggle");
    if (messageSoundToggle) {
        syncMessageSoundButton();
        messageSoundToggle.onclick = function () {
            messageSoundEnabled = !messageSoundEnabled;
            try { window.localStorage.setItem(messageSoundStorageKey, messageSoundEnabled ? "1" : "0"); }
            catch (ignoreSaveMessageSound) {}
            syncMessageSoundButton();
            if (messageSoundEnabled) unlockMessageSound();
        };
    }
    if (document.addEventListener) {
        document.addEventListener("pointerdown", unlockMessageSound, true);
        document.addEventListener("keydown", unlockMessageSound, true);
        document.addEventListener("touchstart", unlockMessageSound, true);
    }
    function text(parent, value) { parent.appendChild(document.createTextNode(value || "")); }
    function elem(tag, className, value) {
        var node = document.createElement(tag); if (className) node.className = className;
        if (value !== undefined && value !== null) text(node, String(value)); return node;
    }
    function renderRoleList(roles, small) {
        var list = elem("span", "chat-role-list" + (small ? " chat-role-list-small" : ""));
        var names = [], roleIndex;
        roles = roles || [];
        for (roleIndex = 0; roleIndex < roles.length; roleIndex++) {
            var roleData = roles[roleIndex] || {}, role = elem("span", "chat-role-badge" + (roleData.champion ? " chat-role-champion" : ""));
            var roleName = String(roleData.name || "");
            names.push(roleName);
            if (roleData.champion) {
                /* The arcade champion's role is drawn entirely by CSS (gold, animated); no inline colours. */
                role.appendChild(elem("span", "chat-role-crown", "\u265B"));
                var championLabel = elem("span", "chat-role-label", roleName);
                championLabel.setAttribute("data-gold-text", roleName);
                role.appendChild(championLabel);
                list.appendChild(role);
                continue;
            }
            if (roleData.image_url) {
                var roleIcon = document.createElement("img");
                roleIcon.className = "chat-role-icon"; roleIcon.src = roleData.image_url;
                roleIcon.alt = ""; roleIcon.loading = "lazy"; role.appendChild(roleIcon);
            }
            role.appendChild(elem("span", "chat-role-label", roleName));
            if (/^#[0-9a-f]{6}$/i.test(roleData.color || "")) {
                role.style.color = roleData.color; role.style.borderColor = roleData.color;
            }
            list.appendChild(role);
        }
        if (names.length) list.title = names.join(", ");
        return list;
    }
    function captureChatMediaScrollState() {
        var scroller = findHistoryScrollElement();
        return {
            scroller: scroller,
            stickToBottom: renderingChatMessagesStickToBottom !== null ?
                renderingChatMessagesStickToBottom : !!(scroller && nearBottom(scroller)),
            userScrollRevision: manualChatScrollRevision
        };
    }
    function scrollChatToBottom(scroller) {
        var box = byId("chat-messages");
        scroller = scroller || findHistoryScrollElement();
        if (scroller) scroller.scrollTop = scroller.scrollHeight;
        if (box && box !== scroller && box.scrollHeight > box.clientHeight + 8) box.scrollTop = box.scrollHeight;
    }
    function restoreChatScrollAfterMediaLoad(state) {
        if (!state || !state.stickToBottom || state.userScrollRevision !== manualChatScrollRevision) return;
        /* Image dimensions are applied before the load event fires. If the
           reader was following the newest message, follow the new bottom too;
           if they scrolled upward while it loaded, leave their position alone. */
        scrollChatToBottom(findHistoryScrollElement() || state.scroller);
    }
    var loadedChatVideos = {};
    function filePreview(parent, file) {
        var wrap = elem("div", "chat-attachment"), url = file.url, mime = file.mime || "";
        if (mime.indexOf("image/") === 0 && mime !== "image/svg+xml") {
            var image = document.createElement("img"), mediaScrollState = captureChatMediaScrollState();
            image.alt = file.name || "Chat image";
            image.loading = "lazy";
            if (image.addEventListener) image.addEventListener("load", function () {
                restoreChatScrollAfterMediaLoad(mediaScrollState);
            }, false);
            else image.onload = function () { restoreChatScrollAfterMediaLoad(mediaScrollState); };
            image.src = url;
            wrap.appendChild(image);
        } else if (mime.indexOf("video/") === 0) {
            /* Videos never load by themselves. Chat shows a light placeholder
               (no <video>, no network request) and builds the real player only
               when the reader clicks it. A video that was already loaded is kept
               when the transcript re-renders, so sending a message never resets
               or silently restarts a video. */
            var keptVideo = file.id ? loadedChatVideos[file.id] : null;
            if (keptVideo && keptVideo.getAttribute("data-loaded") === "1" &&
                !document.documentElement.contains(keptVideo) &&
                keptVideo.querySelector('.filed-video-player[data-filed-player-ready="1"]')) {
                wrap.appendChild(keptVideo);
                keptVideo = true;
            } else keptVideo = null;
            var videoFrame = keptVideo ? null : elem("div", "chat-video-embed");
            if (videoFrame) {
                var videoName = file.name || "Chat video";
                var loadButton = elem("button", "chat-video-load");
                loadButton.type = "button";
                loadButton.setAttribute("aria-label", "Load video: " + videoName);
                loadButton.appendChild(elem("span", "chat-video-load-icon", "[ > ]"));
                loadButton.onclick = function () {
                    if (videoFrame.getAttribute("data-loaded") === "1") return;
                    videoFrame.setAttribute("data-loaded", "1");
                    var player = elem("div", "filed-video-player chat-video-player");
                    var playerStartUrl = file.id ? "/chat/stream/start?id=" + encodeURIComponent(file.id) : "";
                    player.setAttribute("data-original-url", url);
                    player.setAttribute("data-start-url", playerStartUrl);
                    player.setAttribute("data-autoplay", "0");
                    player.setAttribute("data-click-started", "1");
                    player.setAttribute("data-title", videoName);
                    player.setAttribute("data-source-mime", mime);
                    if (playerStartUrl) player.setAttribute("data-transcode-on-unsupported", "1");
                    var video = document.createElement("video");
                    video.className = "preview chat-video-preview";
                    video.playsInline = true;
                    video.preload = "auto";
                    video.title = videoName;
                    video.setAttribute("aria-label", "Video attachment: " + videoName);
                    video.src = url;
                    var playerFrame = elem("div", "filed-video-frame");
                    playerFrame.appendChild(video);
                    player.appendChild(playerFrame);
                    videoFrame.removeChild(loadButton);
                    videoFrame.appendChild(player);
                    if (file.id) loadedChatVideos[file.id] = videoFrame;
                    if (window.FiledInitVideoPlayer) window.FiledInitVideoPlayer(player);
                };
                videoFrame.appendChild(loadButton);
                wrap.appendChild(videoFrame);
            }
        } else if (mime.indexOf("audio/") === 0) {
            var audio = document.createElement("audio");
            audio.controls = true;
            audio.preload = "none";
            audio.src = url;
            audio.setAttribute("aria-label", "Audio attachment: " + (file.name || "audio file"));
            /* The general audio shim retries the same source, so chat attachments
               manage unsupported codecs here and request a real PCM WAV fallback. */
            audio.setAttribute("data-filed-audio-managed", "1");
            if (file.id) {
                audio.setAttribute("data-filed-audio-id", file.id);
                audio.setAttribute("data-filed-audio-mime", mime);
                var wavStatus = elem("span", "filed-audio-transcode-status");
                wavStatus.setAttribute("role", "status");
                wavStatus.setAttribute("aria-live", "polite");
                wrap.appendChild(audio);
                wrap.appendChild(wavStatus);
                var wavStarted = false, wavReady = false, manualPlayRequested = false;
                var playerSlot = "audio_" + String(new Date().getTime()) + "_" + Math.random().toString(16).slice(2, 10);
                function setWavStatus(message) { wavStatus.textContent = message || ""; }
                function requestWavFallback() {
                    if (wavStarted || wavReady) return;
                    wavStarted = true;
                    audio._filedWavConverting = true;
                    setWavStatus("This browser cannot play this audio format. Preparing a WAV copy...");
                    var startRequest = new XMLHttpRequest();
                    var startUrl = "/chat/stream/start?id=" + encodeURIComponent(file.id) +
                        "&quality=wav&player=" + encodeURIComponent(playerSlot);
                    startRequest.open("GET", startUrl, true);
                    startRequest.onreadystatechange = function () {
                        if (startRequest.readyState !== 4) return;
                        var job;
                        try { job = JSON.parse(startRequest.responseText || "{}"); } catch (ignoreJson) { job = null; }
                        if (startRequest.status !== 200 || !job || !job.ok) {
                            audio._filedWavConverting = false;
                            setWavStatus("WAV conversion failed: " + (job && job.error ? job.error : "server error"));
                            return;
                        }
                        pollWavStatus(job.status_url, job.media_url);
                    };
                    try { startRequest.send(null); }
                    catch (ignoreRequest) {
                        audio._filedWavConverting = false;
                        setWavStatus("Could not start WAV conversion.");
                    }
                }
                function pollWavStatus(statusUrl, mediaUrl) {
                    var statusRequest = new XMLHttpRequest();
                    statusRequest.open("GET", statusUrl, true);
                    statusRequest.onreadystatechange = function () {
                        if (statusRequest.readyState !== 4) return;
                        var state;
                        try { state = JSON.parse(statusRequest.responseText || "{}"); } catch (ignoreStatusJson) { state = null; }
                        if (statusRequest.status === 200 && state && state.status === "ready") {
                            wavReady = true;
                            audio._filedWavConverting = false;
                            audio.pause();
                            audio.src = mediaUrl;
                            setWavStatus("WAV compatibility copy ready.");
                            if (manualPlayRequested) {
                                var playWhenReady = function () {
                                    if (audio.removeEventListener) audio.removeEventListener("canplay", playWhenReady, false);
                                    var playback = audio.play();
                                    if (playback && playback.catch) playback.catch(function () { setWavStatus("Press Play to start the converted audio."); });
                                };
                                if (audio.addEventListener) audio.addEventListener("canplay", playWhenReady, false);
                                else audio.oncanplay = playWhenReady;
                            }
                            audio.load();
                            return;
                        }
                        if (state && state.status === "error") {
                            audio._filedWavConverting = false;
                            setWavStatus("WAV conversion failed: " + (state.error || "FFmpeg error"));
                            return;
                        }
                        setWavStatus(state && state.message ? state.message : "Converting audio to WAV...");
                        window.setTimeout(function () { pollWavStatus(statusUrl, mediaUrl); }, 700);
                    };
                    try { statusRequest.send(null); }
                    catch (ignoreStatusRequest) { window.setTimeout(function () { pollWavStatus(statusUrl, mediaUrl); }, 1200); }
                }
                if (audio.addEventListener) {
                    audio.addEventListener("play", function () {
                        manualPlayRequested = true;
                        if (audio._filedWavConverting) {
                            audio.pause();
                            setWavStatus("Preparing WAV audio. It will start when ready...");
                        }
                    }, false);
                    audio.addEventListener("playing", function () { manualPlayRequested = false; }, false);
                    audio.addEventListener("error", function () {
                        if (!wavReady) requestWavFallback();
                    }, false);
                } else {
                    audio.onplay = function () {
                        if (audio._filedWavConverting) { manualPlayRequested = true; audio.pause(); }
                    };
                    audio.onerror = function () { if (!wavReady) requestWavFallback(); };
                }
                var playable = "";
                try { playable = audio.canPlayType(mime) || ""; } catch (ignoreCanPlayType) {}
                if (!playable || playable === "no") requestWavFallback();
            } else {
                audio.src = url;
                wrap.appendChild(audio);
            }
        } else if (mime === "application/pdf") {
            /* The 360px media cap on .chat-attachment would clip nothing (overflow is visible) and let the
               420px viewer paint over the next messages, so PDFs get their own box that grows with the frame. */
            wrap.className += " chat-attachment-pdf";
            var frame = document.createElement("iframe"); frame.className = "chat-pdf-embed";
            frame.loading = "lazy"; frame.title = file.name || "PDF attachment"; frame.src = url; wrap.appendChild(frame);
        }
        if (file.noDownload) { parent.appendChild(wrap); return wrap; }
        var downloadUrl = url + (url.indexOf("?") >= 0 ? "&" : "?") + "download=1";
        var link = elem("a", "chat-attachment-download", file.name);
        link.href = downloadUrl;
        link.setAttribute("download", file.name || "download");
        link.title = "Download " + (file.name || "attachment");
        wrap.appendChild(link); parent.appendChild(wrap);
        return wrap;
    }
    function soundEmbed(parent, relativePath, autoplay) {
        var parts = String(relativePath || "").split("/");
        if (parts.length < 3 || parts[0] !== "memes" || parts[1] !== "sounds") return false;
        for (var i = 0; i < parts.length; i++) {
            if (!parts[i] || parts[i] === "." || parts[i] === ".." || parts[i].charAt(0) === ".") return false;
        }
        var wrap = elem("span", "chat-sound-embed");
        var label = parts[parts.length - 1];
        wrap.appendChild(elem("span", "chat-sound-label", "Sound: " + label));
        var audioUrl = "/chat/sound?path=" + encodeURIComponent(parts.join("/"));
        var audio = null;
        function getSoundAudio() {
            if (!audio) {
                /* Use the explicit JavaScript Audio API rather than relying on
                   the browser's rendered <audio> controls for sound embeds. */
                audio = new Audio(audioUrl);
                audio.preload = "none";
                audio.volume = 0.35;
            }
            return audio;
        }
        var play = elem("button", "chat-sound-play", "Play");
        play.type = "button";
        play.onclick = function () {
            try {
                var sound = getSoundAudio();
                sound.currentTime = 0;
                var result = sound.play();
                if (result && result.catch) result.catch(function () { play.textContent = "Playback blocked"; });
            } catch (ignoreAudio) { play.textContent = "Playback blocked"; }
        };
        wrap.appendChild(play);
        if (autoplay && soundAutoplayEnabled && Date.now() - lastAutoSoundAt >= 1800) {
            lastAutoSoundAt = Date.now();
            try {
                var automatic = getSoundAudio().play();
                if (automatic && automatic.catch) automatic.catch(function () {});
            } catch (ignoreAutoplay) {}
        }
        parent.appendChild(wrap);
        return true;
    }
    function youtubeVideoInfo(url) {
        var parsed = document.createElement("a"), host, path, id = "", queryMatch;
        try { parsed.href = url; } catch (ignoreYoutubeUrl) { return null; }
        if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
        host = String(parsed.hostname || "").toLowerCase();
        path = String(parsed.pathname || "");
        if (host === "youtu.be") {
            id = path.replace(/^\/+/, "").split("/")[0];
        } else if (host === "youtube.com" || host === "www.youtube.com" ||
                host === "m.youtube.com" || host === "music.youtube.com" ||
                host === "youtube-nocookie.com" || host === "www.youtube-nocookie.com") {
            if (path === "/watch" || path === "/watch/") {
                queryMatch = String(parsed.search || "").match(/[?&]v=([^&]+)/i);
                if (queryMatch) {
                    try { id = decodeURIComponent(queryMatch[1].replace(/\+/g, "%20")); }
                    catch (ignoreYoutubeId) { id = queryMatch[1]; }
                }
            } else {
                queryMatch = path.match(/^\/(?:shorts|embed|live)\/([A-Za-z0-9_-]{11})(?:\/|$)/i);
                if (queryMatch) id = queryMatch[1];
            }
        }
        if (!/^[A-Za-z0-9_-]{11}$/.test(id)) return null;
        return {id: id, url: url, canonical: "https://www.youtube.com/watch?v=" + id};
    }
    function loadYoutubePreview(info, callback) {
        var cached = youtubePreviewCache[info.id];
        if (cached) { callback(cached); return; }
        if (youtubePreviewPending[info.id]) {
            youtubePreviewPending[info.id].push(callback);
            return;
        }
        youtubePreviewPending[info.id] = [callback];
        var request = new XMLHttpRequest();
        function finish(data) {
            var callbacks = youtubePreviewPending[info.id] || [];
            delete youtubePreviewPending[info.id];
            youtubePreviewCache[info.id] = data || {title: "YouTube video"};
            for (var i = 0; i < callbacks.length; i++) {
                try { callbacks[i](youtubePreviewCache[info.id]); } catch (ignoreYoutubeCallback) {}
            }
        }
        try {
            request.open("GET", "https://www.youtube.com/oembed?format=json&url=" + encodeURIComponent(info.canonical), true);
            request.timeout = 8000;
            request.onreadystatechange = function () {
                if (request.readyState !== 4) return;
                if (request.status >= 200 && request.status < 300) {
                    try {
                        var response = JSON.parse(request.responseText);
                        finish({title: String(response.title || "YouTube video")});
                    } catch (ignoreYoutubeJson) { finish(null); }
                } else finish(null);
            };
            request.onerror = function () { finish(null); };
            request.ontimeout = function () { finish(null); };
            request.send(null);
        } catch (ignoreYoutubeRequest) { finish(null); }
    }
    function youtubePreview(parent, url) {
        var info = youtubeVideoInfo(url);
        if (!info) return false;
        /* Keep YouTube previews deliberately simple: one thumbnail and its
           title. No play badge, channel row, separator characters or metadata. */
        var card = elem("a", "chat-youtube-card");
        var image = document.createElement("img");
        var title = elem("span", "chat-youtube-title", "Loading video title...");
        card.href = info.url;
        card.target = "_blank";
        card.rel = "noopener noreferrer";
        card.title = "Open this video on YouTube";
        image.className = "chat-youtube-thumbnail";
        image.src = "https://i.ytimg.com/vi/" + info.id + "/hqdefault.jpg";
        image.alt = "YouTube thumbnail";
        image.loading = "lazy";
        image.onerror = function () { image.style.display = "none"; };
        card.appendChild(image);
        card.appendChild(title);
        parent.appendChild(card);
        loadYoutubePreview(info, function (metadata) {
            if (!title.parentNode) return;
            title.textContent = metadata.title || "YouTube video";
            card.title = title.textContent + " — Open on YouTube";
        });
        return true;
    }
    function trimPathPunctuation(value) {
        var path = value, suffix = "";
        while (path && /[.,;:!?)]$|\|$/.test(path)) {
            suffix = path.charAt(path.length - 1) + suffix;
            path = path.substring(0, path.length - 1);
        }
        return {path: path, suffix: suffix};
    }
    function filePathAnchor(path, result) {
        var link = elem("a", "chat-file-path-link", path);
        link.href = result.url;
        link.title = "Open " + (result.name || path) + " in Filed";
        return link;
    }
    /* Paths may contain spaces. The server is given the rest of the line from
       the typed path onward and answers with the longest path that really
       exists ("matched"); the extra words are then folded into the link. */
    var keptPathEmbeds = {};
    function pathLookupText(token, rest) {
        var line = String(rest || "").split(/[\r\n]/)[0];
        if (line.indexOf(token) !== 0 || token.charAt(0) !== "/") return token;
        var end = 0, count = 0, m, re = /\S+/g;
        while ((m = re.exec(line)) !== null && count < 16) { end = m.index + m[0].length; count++; }
        return line.substring(0, end) || token;
    }
    function absorbFollowingText(node, extra) {
        /* Remove `extra` (source text) from the nodes after `node`. All-or-nothing:
           first check that those nodes really hold exactly that text. */
        var plan = [], remaining = extra, cur = node.nextSibling, t;
        while (remaining && cur) {
            if (cur.nodeType === 3) t = cur.nodeValue;
            else if (cur.nodeType === 1 && /^(SPAN|A)$/.test(cur.nodeName) && !cur.querySelector("*")) t = cur.textContent;
            else return false;
            if (t.length <= remaining.length && remaining.indexOf(t) === 0) {
                plan.push({node: cur, keep: ""}); remaining = remaining.substring(t.length);
            } else if (cur.nodeType === 3 && t.indexOf(remaining) === 0) {
                plan.push({node: cur, keep: t.substring(remaining.length)}); remaining = "";
            } else return false;
            cur = cur.nextSibling;
        }
        if (remaining) return false;
        for (var i = 0; i < plan.length; i++) {
            if (plan[i].keep) plan[i].node.nodeValue = plan[i].keep;
            else if (plan[i].node.parentNode) plan[i].node.parentNode.removeChild(plan[i].node);
        }
        return true;
    }
    function pathEmbed(anchor, media) {
        /* Images, video and audio typed as a path show up inline. Video is a
           click-to-load placeholder and audio does not preload, so nothing
           plays or downloads by itself. */
        var host = anchor.parentNode;
        if (!host || !media || !media.url) return;
        var key = "path:" + (media.key || media.url);
        var kept = keptPathEmbeds[key];
        var anchorNext = anchor.nextSibling;
        if (kept && !document.documentElement.contains(kept)) {
            host.insertBefore(kept, anchorNext);
            return;
        }
        var holder = document.createDocumentFragment();
        var wrap = filePreview(holder, {url: media.url, mime: media.mime, name: anchor.textContent, noDownload: true});
        if (!wrap) return;
        wrap.className += " chat-path-embed";
        if (media.type !== "image") keptPathEmbeds[key] = wrap;
        host.insertBefore(wrap, anchorNext);
    }
    function filePathLink(parent, rawPath, rest, embed) {
        var split = trimPathPunctuation(rawPath), path = split.path;
        if (!path || path === "/") return false;
        var lookup = pathLookupText(rawPath, rest);
        var placeholder = elem("span", "chat-file-path-pending", path);
        parent.appendChild(placeholder);
        function apply(result) {
            if (!placeholder.parentNode) return;
            var host = placeholder.parentNode, label = path, tail = split.suffix, replacement;
            if (result && result.ok && result.url) {
                var matched = String(result.matched || path), extra = matched.substring(path.length), used;
                if (extra && matched.indexOf(path) === 0) {
                    /* The path may continue through punctuation that looked like a
                       trailing mark (e.g. "yt_vids!! (notes)/"): first use up that
                       punctuation, then take the rest from the following text. */
                    used = Math.min(extra.length, split.suffix.length);
                    if (split.suffix.substring(0, used) === extra.substring(0, used) &&
                        absorbFollowingText(placeholder, extra.substring(used))) {
                        label = matched;
                        tail = split.suffix.substring(used);
                    }
                }
                replacement = filePathAnchor(label, result);
            } else replacement = document.createTextNode(path);
            host.replaceChild(replacement, placeholder);
            if (tail) host.insertBefore(document.createTextNode(tail), replacement.nextSibling);
            if (embed && result && result.ok && result.media && replacement.nodeType === 1) pathEmbed(replacement, result.media);
        }
        var cached = filePathLookupCache[lookup];
        if (cached) { apply(cached); return true; }
        if (filePathLookupPending[lookup]) {
            filePathLookupPending[lookup].push(apply);
            return true;
        }
        filePathLookupPending[lookup] = [apply];
        xhr("GET", "/chat/path-link?path=" + encodeURIComponent(path) + (lookup !== path ? "&text=" + encodeURIComponent(lookup) : ""), null, function (code, data) {
            var result = code >= 200 && code < 300 && data && data.ok ? data : {ok: false};
            filePathLookupCache[lookup] = result;
            var callbacks = filePathLookupPending[lookup] || [];
            delete filePathLookupPending[lookup];
            for (var i = 0; i < callbacks.length; i++) {
                try { callbacks[i](result); } catch (ignoreFilePathCallback) {}
            }
        });
        return true;
    }
    function renderAboutMe(parent, value) {
        // Remove the temporary "Loading About Me..." placeholder (and any
        // previous profile content) before adding the fetched bio. Without
        // this reset, the bio was appended after the loading message forever.
        while (parent.firstChild) parent.removeChild(parent.firstChild);
        var source = String(value || "");
        var pathToken = "(?:\\/[^\\/\\s<>?#]+(?:\\/[^\\/\\s<>?#]+)*|[^\\/\\s<>?#]+(?:\\/[^\\/\\s<>?#]+)+)";
        var pattern = new RegExp("https?:\\/\\/[^\\s<>]+|" + pathToken, "ig");
        var start = 0, match;
        while ((match = pattern.exec(source)) !== null) {
            if (match.index > start) text(parent, source.substring(start, match.index));
            var token = match[0];
            var lowerToken = token.toLowerCase();
            if (lowerToken.indexOf("http://") === 0 || lowerToken.indexOf("https://") === 0) {
                var urlParts = trimPathPunctuation(token), cleanUrl = urlParts.path;
                var external = elem("a", "chat-inline-link", cleanUrl);
                external.href = cleanUrl;
                external.target = "_blank";
                external.rel = "noopener noreferrer";
                parent.appendChild(external);
                if (urlParts.suffix) text(parent, urlParts.suffix);
            } else {
                var previousChar = match.index > 0 ? source.charAt(match.index - 1) : "";
                if (/[A-Za-z0-9_.@-]/.test(previousChar) || !filePathLink(parent, token, source.substring(match.index), false)) text(parent, token);
            }
            start = match.index + token.length;
        }
        if (start < source.length) text(parent, source.substring(start));
    }
    function renderBody(parent, value, autoplaySounds) {
        var pathToken = "(?:\\/[^\\/\\s<>?#]+(?:\\/[^\\/\\s<>?#]+)*|[^\\/\\s<>?#]+(?:\\/[^\\/\\s<>?#]+)+)";
        var pattern = new RegExp("(\\[\\[sound:[^\\]\\r\\n]{1,240}\\]\\]|:[a-z][a-z0-9_]{1,23}:|https?:\\/\\/[^\\s<>]+|@[A-Za-z0-9_]{3,24}|" + pathToken + ")", "ig");
        var start = 0, match, autoplayAvailable = !!autoplaySounds;
        while ((match = pattern.exec(value || "")) !== null) {
            var prefix = value.substring(start, match.index);
            var token = match[0];
            if (token.substring(0, 8).toLowerCase() === "[[sound:" && token.substring(token.length - 2) === "]]" ) {
                if (prefix) text(parent, prefix);
                var soundPath = token.substring(8, token.length - 2);
                try { soundPath = decodeURIComponent(soundPath); } catch (ignoreSoundPath) { soundPath = ""; }
                if (soundEmbed(parent, soundPath, autoplayAvailable)) autoplayAvailable = false;
                else text(parent, token);
            } else if (token.charAt(0) === ":" && customEmoji[token.substring(1, token.length - 1)]) {
                if (prefix) text(parent, prefix);
                var image = document.createElement("img"); image.className = "chat-custom-emoji"; image.src = customEmoji[token.substring(1, token.length - 1)]; image.alt = token; parent.appendChild(image);
            } else if (token.charAt(0) === ":" && builtinEmojiShortcodes[token.substring(1, token.length - 1).toLowerCase()]) {
                if (prefix) text(parent, prefix);
                text(parent, builtinEmojiShortcodes[token.substring(1, token.length - 1).toLowerCase()]);
            } else if (token.charAt(0) === "@") {
                if (prefix) text(parent, prefix);
                parent.appendChild(elem("span", "chat-mention", token));
            } else if (token.substring(0, 4).toLowerCase() === "http") {
                var urlParts = trimPathPunctuation(token), cleanUrl = urlParts.path;
                var isYoutubePreview = youtubePreview(parent, cleanUrl);
                if (isYoutubePreview) {
                    /* Pipes commonly arrive as table-style delimiters around
                       pasted links. They are not part of the video preview. */
                    prefix = prefix.replace(/\s*\|\s*$/, " ");
                    urlParts.suffix = urlParts.suffix.replace(/\|/g, "");
                } else {
                    var anchor = elem("a", "chat-inline-link", cleanUrl); anchor.href = cleanUrl; anchor.target = "_blank"; anchor.rel = "noopener noreferrer";
                    if (/\\.(png|jpe?g|gif|webp)(\\?.*)?$/i.test(cleanUrl)) {
                        var image2 = document.createElement("img"); image2.className = "chat-attachment"; image2.src = cleanUrl; image2.alt = "";
                        if (prefix) text(parent, prefix);
                        parent.appendChild(anchor); parent.appendChild(image2);
                    } else {
                        if (prefix) text(parent, prefix);
                        parent.appendChild(anchor);
                    }
                }
                if (isYoutubePreview && prefix) parent.insertBefore(document.createTextNode(prefix), parent.lastChild);
                if (urlParts.suffix) text(parent, urlParts.suffix);
            } else if (token.indexOf("/") >= 0) {
                if (prefix) text(parent, prefix);
                var previousChar = match.index > 0 ? value.charAt(match.index - 1) : "";
                if (/[A-Za-z0-9_.@-]/.test(previousChar)) text(parent, token);
                else if (!filePathLink(parent, token, value.substring(match.index), true)) text(parent, token);
            } else {
                if (prefix) text(parent, prefix);
                text(parent, token);
            }
            start = match.index + token.length;
        }
        if (start < (value || "").length) text(parent, value.substring(start));
    }
    /* Chat markdown: **bold**, ~~strike~~, `code`, ```code blocks```,
       > quotes, # headings, - lists and [text](https://link) or [text](/file/path) links.
       Everything is built with DOM nodes and text, never innerHTML. */
    function mdFindClose(str, from, marker) {
        var idx = from;
        while ((idx = str.indexOf(marker, idx)) !== -1) {
            if (idx > from && !/\s/.test(str.charAt(idx - 1))) return idx;
            idx += marker.length;
        }
        return -1;
    }
    function renderInlineMarkdown(parent, str, autoplay, noLinks, depth) {
        var run = "", i = 0, n = str.length, c, j, m, rest, node;
        function flush() { if (run) { renderBody(parent, run, autoplay); run = ""; } }
        if (depth > 4) { renderBody(parent, str, autoplay); return; }
        while (i < n) {
            c = str.charAt(i);
            rest = str.substring(i);
            if (c === "h" && /^https?:\/\//i.test(rest)) {
                m = /^https?:\/\/[^\s<>]+/i.exec(rest); run += m[0]; i += m[0].length; continue;
            }
            if (c === "[" && rest.indexOf("[[sound:") === 0 && (j = rest.indexOf("]]")) > 0) {
                run += rest.substring(0, j + 2); i += j + 2; continue;
            }
            if (c === "`") {
                j = str.indexOf("`", i + 1);
                if (j > i + 1) {
                    flush(); parent.appendChild(elem("code", "chat-md-code-inline", str.substring(i + 1, j))); i = j + 1; continue;
                }
            }
            if (c === "[" && !noLinks && (m = /^\[([^\]\n]+)\]\(([^)\s]{1,1024})\)/.exec(rest))) {
                var href = m[2], isWeb = /^https?:\/\//i.test(href), isPath = href.charAt(0) === "/" && href.charAt(1) !== "/";
                if (isWeb || isPath) {
                    flush();
                    node = elem("a", "chat-inline-link", "");
                    node.href = href;
                    if (isWeb) { node.target = "_blank"; node.rel = "noopener noreferrer"; }
                    renderInlineMarkdown(node, m[1], false, true, (depth || 0) + 1);
                    parent.appendChild(node); i += m[0].length; continue;
                }
            }
            if (rest.indexOf("**") === 0 && (j = mdFindClose(str, i + 2, "**")) > 0) {
                flush(); node = document.createElement("strong");
                renderInlineMarkdown(node, str.substring(i + 2, j), autoplay, noLinks, (depth || 0) + 1);
                parent.appendChild(node); i = j + 2; continue;
            }
            if (rest.indexOf("~~") === 0 && (j = mdFindClose(str, i + 2, "~~")) > 0) {
                flush(); node = document.createElement("del");
                renderInlineMarkdown(node, str.substring(i + 2, j), autoplay, noLinks, (depth || 0) + 1);
                parent.appendChild(node); i = j + 2; continue;
            }
            run += c; i++;
        }
        flush();
    }
    function renderMarkdownBody(parent, value, autoplay) {
        var lines = String(value || "").split("\n"), i = 0, line, m, last = null, quote;
        function needBreak() { if (last === "text") parent.appendChild(document.createTextNode("\n")); }
        while (i < lines.length) {
            line = lines[i];
            if (/^\s*```/.test(line)) {
                var close = -1, k;
                for (k = i + 1; k < lines.length; k++) { if (/^\s*```\s*$/.test(lines[k])) { close = k; break; } }
                if (close > i) {
                    parent.appendChild(elem("code", "chat-md-code-block", lines.slice(i + 1, close).join("\n")));
                    i = close + 1; last = "block"; continue;
                }
            }
            if ((m = /^\s{0,3}>\s?(.*)$/.exec(line))) {
                quote = elem("div", "chat-md-quote", "");
                var quoted = [m[1]];
                while (i + 1 < lines.length && (m = /^\s{0,3}>\s?(.*)$/.exec(lines[i + 1]))) { quoted.push(m[1]); i++; }
                for (k = 0; k < quoted.length; k++) {
                    renderInlineMarkdown(quote, quoted[k], false, false, 0);
                    if (k < quoted.length - 1) quote.appendChild(document.createTextNode("\n"));
                }
                parent.appendChild(quote); i++; last = "block"; continue;
            }
            if ((m = /^(#{1,3})\s+(.+?)\s*$/.exec(line))) {
                var heading = elem("div", "chat-md-h" + m[1].length, "");
                renderInlineMarkdown(heading, m[2], false, false, 0);
                parent.appendChild(heading); i++; last = "block"; continue;
            }
            if ((m = /^\s*[-*+]\s+(.+)$/.exec(line))) {
                var item = elem("div", "chat-md-li", "");
                item.appendChild(document.createTextNode("• "));
                renderInlineMarkdown(item, m[1], false, false, 0);
                parent.appendChild(item); i++; last = "block"; continue;
            }
            needBreak();
            renderInlineMarkdown(parent, line, autoplay, false, 0);
            i++; last = "text";
            if (i < lines.length && last === "text") { /* newline added by needBreak on the next text line */ }
        }
    }
    function showReplyBanner(message) {
        var banner = byId("chat-reply-banner"); banner.innerHTML = "";
        if (!message) { replyTarget = null; banner.style.display = "none"; return; }
        replyTarget = message;
        banner.style.display = "block";
        var label = elem("span", "", "↳ " + message.sender + " · #" + message.id);
        var cancel = elem("button", "chat-reply-cancel", "×");
        cancel.type = "button"; cancel.setAttribute("aria-label", "Cancel reply");
        cancel.title = "Cancel reply";
        cancel.onclick = function () { showReplyBanner(null); };
        banner.appendChild(label); banner.appendChild(cancel);
    }
    var lastMessageGroup = null;
    function deleteMessage(message) {
        if (!message || !message.can_delete) { commandNotice("You cannot delete that message."); return; }
        if (!window.confirm("Delete message #" + message.id + "?")) return;
        xhr("POST", "/chat/delete", encode({csrf: csrf, path: chatPath, message_id: message.id}), function (code, data) {
            if (code >= 200 && code < 300 && data && data.ok) {
                var node = byId("chat-message-" + message.id), parent = node && node.parentNode;
                if (parent) { parent.removeChild(node); if (!parent.querySelector || !parent.querySelector(".chat-message")) parent.parentNode.removeChild(parent); }
                delete messagesById[String(message.id)];
                delete renderedMessageIds[String(message.id)];
                commandNotice("Deleted message #" + message.id + "."); poll(true);
            } else commandNotice(data && data.error ? data.error : "Unable to delete message.");
        });
    }
    function startMessageEdit(message, item, actions, bodyNode, editedMarker) {
        if (!message || !message.can_edit || item.querySelector(".chat-message-edit-form")) return;
        var form = elem("div", "chat-message-edit-form");
        var field = document.createElement("textarea");
        field.rows = 3; field.maxLength = 4000; field.value = message.body || "";
        field.setAttribute("aria-label", "Edit message " + message.id);
        form.appendChild(field);
        var controls = elem("div", "chat-message-edit-controls");
        var save = elem("button", "quiet-button", "Save"); save.type = "button";
        var cancel = elem("button", "quiet-button", "Cancel"); cancel.type = "button";
        controls.appendChild(save); controls.appendChild(cancel); form.appendChild(controls);
        function closeEditor() {
            if (form.parentNode) form.parentNode.removeChild(form);
            if (bodyNode) bodyNode.style.display = "";
            if (editedMarker) editedMarker.style.display = "";
        }
        cancel.onclick = closeEditor;
        save.onclick = function () {
            var nextBody = field.value;
            if (nextBody.length > 4000) { commandNotice("Messages are limited to 4,000 characters."); return; }
            save.disabled = true; cancel.disabled = true; save.textContent = "Saving...";
            xhr("POST", "/chat/edit", encode({csrf: csrf, path: chatPath, message_id: message.id, body: nextBody}), function (code, data) {
                if (code >= 200 && code < 300 && data && data.ok) {
                    commandNotice("Message #" + message.id + " edited.");
                    poll(true);
                } else {
                    save.disabled = false; cancel.disabled = false; save.textContent = "Save";
                    commandNotice(data && data.error ? data.error : "Unable to edit message.");
                }
            });
        };
        if (field.addEventListener) field.addEventListener("keydown", function (event) {
            event = event || window.event;
            if (event.key === "Escape" || event.keyCode === 27) {
                if (event.preventDefault) event.preventDefault(); closeEditor();
            } else if ((event.ctrlKey || event.metaKey) && (event.key === "Enter" || event.keyCode === 13)) {
                if (event.preventDefault) event.preventDefault(); save.onclick();
            }
        }, false);
        if (bodyNode) bodyNode.style.display = "none";
        if (editedMarker) editedMarker.style.display = "none";
        item.insertBefore(form, actions);
        field.focus();
    }
    var pinnedIds = Object.create(null), canPin = false, pinBarNode = null, pinListOpen = false, pinSignature = "";
    function jumpToMessage(id) {
        var node = byId("chat-message-" + id);
        if (!node) { commandNotice("Message #" + id + " is older than what is loaded. Scroll up to load more history."); return; }
        if (node.scrollIntoView) node.scrollIntoView(true);
        var oldBackground = node.style.backgroundColor;
        node.style.backgroundColor = "#3a3a22";
        window.setTimeout(function () { node.style.backgroundColor = oldBackground; }, 1500);
    }
    var permalinkMessageId = null;
    function readPermalinkMessageId() {
        var match = /[?&]msg=(\d+)/.exec((window.location && window.location.search) || "");
        return match ? match[1] : null;
    }
    function currentUrlWithoutPermalink() {
        var search = (window.location && window.location.search) || "";
        var hash = (window.location && window.location.hash) || "";
        if (!search) return (window.location.pathname || "/") + hash;
        var kept = [], pairs = search.replace(/^\?/, "").split("&"), i;
        for (i = 0; i < pairs.length; i++) if (!/^msg=\d+$/.test(pairs[i])) kept.push(pairs[i]);
        return (window.location.pathname || "/") + (kept.length ? "?" + kept.join("&") : "") + hash;
    }
    function messagePermalinkUrl(id) {
        var url = ((window.location && window.location.href) || "").split("#")[0];
        return url + (url.indexOf("?") === -1 ? "?msg=" : (url.slice(-1) === "?" ? "" : "&msg=")) + encodeURIComponent(id);
    }
    function copyTextToClipboardFallback(text, done) {
        var field = document.createElement("textarea"), copied = false;
        field.value = text;
        field.setAttribute("readonly", "");
        field.style.position = "absolute";
        field.style.left = "-9999px";
        document.body.appendChild(field);
        field.select();
        try { copied = document.execCommand("copy"); } catch (ignoreCopyError) { }
        document.body.removeChild(field);
        done(copied);
    }
    function copyTextToClipboard(text, done) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(text).then(function () { done(true); }, function () { copyTextToClipboardFallback(text, done); });
            return;
        }
        copyTextToClipboardFallback(text, done);
    }
    function copyMessageLink(id) {
        var url = messagePermalinkUrl(id);
        copyTextToClipboard(url, function (copied) {
            commandNotice(copied ? "Link to message #" + id + " copied." : "Copy failed. Link to message #" + id + ": " + url);
        });
    }
    function finishPermalinkJump() {
        permalinkMessageId = null;
        try { if (window.history && window.history.replaceState) window.history.replaceState(null, "", currentUrlWithoutPermalink()); } catch (ignorePermalinkCleanup) { }
    }
    function schedulePermalinkJump() {
        window.setTimeout(function () { tryPermalinkJump(0); }, 150);
    }
    function tryPermalinkJump(attempts) {
        if (permalinkMessageId === null || !isCurrentChatInstance()) return;
        var id = permalinkMessageId;
        if (byId("chat-message-" + id)) {
            finishPermalinkJump();
            jumpToMessage(id);
            return;
        }
        if (olderHasMore && attempts < 60) {
            loadOlderMessages();
            window.setTimeout(function () { tryPermalinkJump(attempts + 1); }, 250);
        } else {
            finishPermalinkJump();
            commandNotice("Message #" + id + " was not found in this chat.");
        }
    }
    function refreshPinButtons() {
        var buttons = document.querySelectorAll ? document.querySelectorAll(".chat-pin-message") : [], i, id;
        for (i = 0; i < buttons.length; i++) {
            id = buttons[i].getAttribute("data-id");
            buttons[i].textContent = pinnedIds[String(id)] ? "Unpin" : "Pin";
        }
    }
    function togglePin(message, forcePin) {
        var pin = forcePin === undefined ? !pinnedIds[String(message.id)] : !!forcePin;
        xhr("POST", "/chat/pin", encode({csrf: csrf, path: chatPath, message_id: message.id, pin: pin ? "1" : "0"}), function (code, data) {
            if (code >= 200 && code < 300 && data && data.ok) {
                renderPins(data.pins || [], canPin);
                commandNotice((pin ? "Pinned" : "Unpinned") + " message #" + message.id + ".");
            } else commandNotice(data && data.error ? data.error : "Unable to change that pin.");
        });
    }
    function renderPins(pins, allowPin) {
        var i, pin, row, head, list, box = byId("chat-messages"), wrap = box && box.parentNode;
        canPin = !!allowPin;
        pinnedIds = Object.create(null);
        for (i = 0; i < pins.length; i++) pinnedIds[String(pins[i].id)] = true;
        refreshPinButtons();
        var signature = JSON.stringify(pins) + "|" + (pinListOpen ? 1 : 0) + "|" + (canPin ? 1 : 0);
        if (signature === pinSignature) return;
        pinSignature = signature;
        if (!wrap || !wrap.parentNode) return;
        if (!pinBarNode) {
            pinBarNode = elem("div", "chat-pin-bar");
            wrap.parentNode.insertBefore(pinBarNode, wrap);
        }
        pinBarNode.innerHTML = "";
        pinBarNode.style.display = pins.length ? "block" : "none";
        if (!pins.length) return;
        head = elem("button", "chat-pin-toggle", (pinListOpen ? "\u25BE " : "\u25B8 ") + "Pinned messages (" + pins.length + ")");
        head.type = "button";
        head.setAttribute("aria-expanded", pinListOpen ? "true" : "false");
        head.onclick = function () { pinListOpen = !pinListOpen; pinSignature = ""; renderPins(pins, canPin); };
        pinBarNode.appendChild(head);
        if (!pinListOpen) return;
        list = elem("div", "chat-pin-list");
        pins.forEach(function (item) {
            row = elem("div", "chat-pin-row");
            var jump = elem("button", "chat-pin-jump", "#" + item.id + " " + item.sender + ": " + (item.body || (item.has_file ? "[attachment]" : "")));
            jump.type = "button"; jump.title = "Jump to message #" + item.id + (item.pinned_by ? " (pinned by " + item.pinned_by + ")" : "");
            jump.onclick = function () { jumpToMessage(item.id); };
            row.appendChild(jump);
            if (canPin) {
                var unpin = elem("button", "chat-pin-remove", "Unpin"); unpin.type = "button";
                unpin.onclick = function () { togglePin({id: item.id}, false); };
                row.appendChild(unpin);
            }
            list.appendChild(row);
        });
        pinBarNode.appendChild(list);
    }
    function renderMessage(message) {
        messagesById[String(message.id)] = message;
        var item = elem("div", "chat-message"); item.id = "chat-message-" + message.id;
        item.appendChild(elem("span", "chat-message-id", "#" + message.id + " "));
        if (message.reply_to) item.appendChild(elem("div", "chat-reply-quote", "↳ " + (message.reply_sender || "Message") + ": " + (message.reply_body || "[attachment]")));
        var bodyNode = null, editedMarker = null;
        if (message.body) {
            bodyNode = elem("span", "chat-message-body");
            renderMarkdownBody(bodyNode, message.body, !!message._autoplay_sounds); item.appendChild(bodyNode);
        }
        if (message.edited) { editedMarker = elem("span", "chat-edited-marker", "edited"); item.appendChild(editedMarker); }
        var messageFiles = message.files && message.files.length ? message.files : (message.file ? [message.file] : []);
        for (var attachmentIndex = 0; attachmentIndex < messageFiles.length; attachmentIndex++) filePreview(item, messageFiles[attachmentIndex]);
        var moreButton = elem("button", "chat-message-more", "⋯"); moreButton.type = "button";
        moreButton.setAttribute("aria-label", "Show message actions");
        moreButton.setAttribute("aria-expanded", "false");
        item.appendChild(moreButton);
        function setActionsOpen(open) {
            var hasOpenClass = (" " + item.className + " ").indexOf(" actions-open ") !== -1;
            if (open && !hasOpenClass) item.className += " actions-open";
            else if (!open && hasOpenClass) item.className = item.className.replace(/\s*actions-open/g, "");
            moreButton.setAttribute("aria-expanded", open ? "true" : "false");
        }
        moreButton.onclick = function (event) {
            if (event && event.stopPropagation) event.stopPropagation();
            var isOpen = (" " + item.className + " ").indexOf(" actions-open ") !== -1;
            setActionsOpen(!isOpen);
            return false;
        };
        var actions = elem("span", "chat-message-actions-inline");
        var replyButton = elem("button", "", "Reply"); replyButton.type = "button";
        replyButton.onclick = function () { setActionsOpen(false); showReplyBanner(message); byId("chat-compose").focus(); };
        var reactButton = elem("button", "chat-message-react", "React"); reactButton.type = "button";
        reactButton.onclick = function (event) {
            if (event && event.stopPropagation) event.stopPropagation();
            if (event && event.preventDefault) event.preventDefault();
            setActionsOpen(false); showReactionPicker(message); return false;
        };
        var linkButton = elem("button", "chat-message-link", "Link"); linkButton.type = "button";
        linkButton.title = "Copy a link to this message";
        linkButton.onclick = function () { setActionsOpen(false); copyMessageLink(message.id); };
        actions.appendChild(replyButton); actions.appendChild(reactButton); actions.appendChild(linkButton);
        if (message.can_edit) {
            var editButton = elem("button", "chat-edit-message", "Edit"); editButton.type = "button";
            editButton.onclick = function () { setActionsOpen(false); startMessageEdit(message, item, actions, bodyNode, editedMarker); };
            actions.appendChild(editButton);
        }
        if (canPin) {
            var pinButton = elem("button", "chat-pin-message", pinnedIds[String(message.id)] ? "Unpin" : "Pin"); pinButton.type = "button";
            pinButton.setAttribute("data-id", message.id);
            pinButton.onclick = function () { setActionsOpen(false); togglePin(message); };
            actions.appendChild(pinButton);
        }
        if (message.can_delete) {
            var deleteButton = elem("button", "chat-delete-message", "Delete"); deleteButton.type = "button";
            deleteButton.onclick = function () { setActionsOpen(false); deleteMessage(message); }; actions.appendChild(deleteButton);
        }
        item.appendChild(actions);
        var reactionWrap = renderReactionBar(message);
        if (reactionWrap) item.appendChild(reactionWrap);
        return item;
    }
    function renderMessageHeader(message) {
        var head = elem("div", "chat-message-head");
        if (message.avatar_url) {
            var avatar = document.createElement("img"); avatar.className = "chat-avatar";
            avatar.src = message.avatar_url; avatar.alt = ""; avatar.loading = "lazy"; head.appendChild(avatar);
        }
        var isHaxCat = isHaxCatUsername(message.sender_username || message.sender);
        var hasCustomNameColor = !!message.name_color_override && /^#[0-9a-f]{6}$/i.test(message.name_color || "");
        var gold = goldKind(message);
        var nameClass = gold ? goldNameClass(gold) : (isHaxCat ? "chat-haxcat-name" : (message.is_root && !hasCustomNameColor ? "chat-root-name" : "chat-user-name"));
        var name;
        if (message.sender_id) {
            name = elem("button", "chat-profile-name " + nameClass, message.sender);
            name.type = "button";
            name.setAttribute("aria-label", "Open " + message.sender + " profile");
            name.onclick = (function (personId) { return function () { openUserProfile(personId); }; })(message.sender_id);
        } else {
            name = elem("strong", nameClass, message.sender);
        }
        setRootNameGlowText(name, message.sender, !isHaxCat && message.is_root && !hasCustomNameColor);
        setGoldText(name, message.sender, gold);
        if (!gold && !isHaxCat && (!message.is_root || hasCustomNameColor) && /^#[0-9a-f]{6}$/i.test(message.name_color || "")) name.style.color = message.name_color;
        head.appendChild(name);
        if (message.sender_id) {
            var listening = elem("span", "chat-listening", "");
            listening.setAttribute("data-listening-uid", String(message.sender_id));
            listening.setAttribute("data-listening-name", String(message.sender || ""));
            listening.hidden = true;
            listening.style.display = "none";
            head.appendChild(listening);
        }
        var roles = message.roles || [];
        if (roles.length) head.appendChild(renderRoleList(roles, false));
        head.appendChild(elem("span", "chat-message-time", "· " + new Date(message.created * 1000).toLocaleTimeString()));
        return head;
    }
    function nearBottom(node) { return node.scrollHeight - node.scrollTop - node.clientHeight < 100; }
    function existingRenderedMessage(messageId) {
        var box = byId("chat-messages");
        var node = byId("chat-message-" + String(messageId));
        return box && node && box.contains(node) ? node : null;
    }
    function dedupeRenderedMessageDom() {
        var box = byId("chat-messages");
        if (!box || !box.querySelectorAll) return;
        var nodes = box.querySelectorAll(".chat-message[id]"), kept = Object.create(null);
        for (var i = 0; i < nodes.length; i++) {
            var node = nodes[i], key = String(node.id || "");
            if (!key) continue;
            if (kept[key]) {
                if (node.parentNode) node.parentNode.removeChild(node);
            } else kept[key] = node;
        }
        var groups = box.querySelectorAll(".chat-message-group");
        for (var g = 0; g < groups.length; g++) {
            if ((!groups[g].querySelector || !groups[g].querySelector(".chat-message")) && groups[g].parentNode) {
                groups[g].parentNode.removeChild(groups[g]);
            }
        }
    }
    function renderMessages(messages, initial) {
        var box = byId("chat-messages"), scrollTarget = findHistoryScrollElement();
        var shouldScroll = initial || nearBottom(scrollTarget || box), i, message, group, grouped;
        var hasNewIncomingMessage = false;
        var previousMediaStick = renderingChatMessagesStickToBottom;
        renderingChatMessagesStickToBottom = shouldScroll;
        for (i = 0; i < messages.length; i++) {
            message = messages[i];
            if (!message || message.id === undefined || message.id === null) continue;
            var messageKey = String(message.id);
            /* A byte cursor can restart from the tail after an edit/delete
               replaces the transcript inode. Never append an ID already on
               screen; refresh its existing node only if the record changed. */
            var existingNode = existingRenderedMessage(message.id);
            if (renderedMessageIds[messageKey] || !!existingNode) {
                renderedMessageIds[messageKey] = true;
                message._autoplay_sounds = false;
                var priorMessage = messagesById[messageKey];
                if (existingNode && priorMessage && JSON.stringify(priorMessage) !== JSON.stringify(message) && existingNode.parentNode) {
                    existingNode.parentNode.replaceChild(renderMessage(message), existingNode);
                }
                continue;
            }
            renderedMessageIds[messageKey] = true;
            var isNewMessage = !!(initialChatLoadComplete && !seenMessageIds[messageKey]);
            var messageSender = String(message.sender_username || message.sender || "").toLowerCase();
            var isOwnMessage = !!(currentChatUsername && messageSender === currentChatUsername);
            if (isNewMessage && !isOwnMessage) hasNewIncomingMessage = true;
            if (isNewMessage && !isOwnMessage && messageMentionsMe(message)) {
                pingSoundPending = true;
                window.FiledPingedMessages[messageKey] = true;
            }
            message._autoplay_sounds = isNewMessage;
            seenMessageIds[messageKey] = true;
            grouped = !!(lastMessageGroup && lastMessageGroup.sender === message.sender &&
                         message.created >= lastMessageGroup.created && message.created - lastMessageGroup.created <= 300 &&
                         new Date(message.created * 1000).toDateString() === new Date(lastMessageGroup.created * 1000).toDateString());
            if (!grouped) {
                group = elem("div", "chat-message-group");
                var head = renderMessageHeader(message);
                group.appendChild(head); box.appendChild(group); lastMessageGroup = {sender: message.sender, created: message.created, node: group};
            } else { group = lastMessageGroup.node; lastMessageGroup.created = message.created; }
            group.appendChild(renderMessage(message));
            if (message.id > lastId) lastId = message.id;
            if (!oldestId || message.id < oldestId) oldestId = message.id;
        }
        renderingChatMessagesStickToBottom = previousMediaStick;
        dedupeRenderedMessageDom();
        if (hasNewIncomingMessage) playMessageNotificationSound();
        if (shouldScroll) scrollChatToBottom(scrollTarget || box);
    }
    function prependOlderMessages(messages) {
        if (!messages || !messages.length) return;
        var box = byId("chat-messages"), fragment = document.createDocumentFragment();
        var sentinel = ensureHistorySentinel();
        var loading = byId("chat-history-loading");
        var scroller = findHistoryScrollElement();
        var oldHeight = scroller ? scroller.scrollHeight : box.scrollHeight;
        var oldTop = scroller ? scroller.scrollTop : box.scrollTop;
        var previous = null, group = null, i, message, grouped, head;
        var previousMediaStick = renderingChatMessagesStickToBottom;
        renderingChatMessagesStickToBottom = false;
        for (i = 0; i < messages.length; i++) {
            message = messages[i];
            if (!message || message.id === undefined || message.id === null) continue;
            var messageKey = String(message.id);
            if (renderedMessageIds[messageKey] || existingRenderedMessage(message.id)) {
                renderedMessageIds[messageKey] = true;
                continue;
            }
            renderedMessageIds[messageKey] = true;
            message._autoplay_sounds = false;
            seenMessageIds[messageKey] = true;
            grouped = !!(previous && previous.sender === message.sender &&
                message.created >= previous.created && message.created - previous.created <= 300 &&
                new Date(message.created * 1000).toDateString() === new Date(previous.created * 1000).toDateString());
            if (!grouped) {
                group = elem("div", "chat-message-group");
                head = renderMessageHeader(message);
                group.appendChild(head); fragment.appendChild(group);
            }
            group.appendChild(renderMessage(message));
            previous = message;
        }
        renderingChatMessagesStickToBottom = previousMediaStick;
        if (loading && loading.parentNode === box && loading.nextSibling) box.insertBefore(fragment, loading.nextSibling);
        else if (sentinel && sentinel.nextSibling) box.insertBefore(fragment, sentinel.nextSibling);
        else box.appendChild(fragment);
        dedupeRenderedMessageDom();
        if (scroller) scroller.scrollTop = oldTop + (scroller.scrollHeight - oldHeight);
        else box.scrollTop = oldTop + (box.scrollHeight - oldHeight);
        if (!oldestId || messages[0].id < oldestId) oldestId = messages[0].id;
    }
    /* Show what each person is listening to, but only on their most recent message. */
    function refreshListening() {
        var messagesBox = byId("chat-messages");
        if (!messagesBox) return;
        var spans = messagesBox.querySelectorAll(".chat-listening"), latest = {}, i, uid;
        for (i = 0; i < spans.length; i++) latest[spans[i].getAttribute("data-listening-uid")] = spans[i];
        for (i = 0; i < spans.length; i++) {
            var span = spans[i];
            uid = span.getAttribute("data-listening-uid");
            var song = listeningByUser[uid] || null;
            var title = typeof song === "string" ? song : (song && song.title) || "";
            var show = !!title && latest[uid] === span;
            /* The hidden property is missing in some older browsers; inline display works there. */
            span.hidden = !show;
            span.style.display = show ? "" : "none";
            setSongText(span, show ? "\u266a " + title : "");
            span.title = show ? "Listening to " + title + " · Open song details" : "";
            span.setAttribute("role", "button");
            span.setAttribute("tabindex", show ? "0" : "-1");
            span.setAttribute("aria-label", show ? "Show song details for " + title : "");
            span.onclick = show ? function (event) {
                event = event || window.event;
                stopSongEvent(event);
                var id = this.getAttribute("data-listening-uid");
                openListeningSong(listeningByUser[id], this.getAttribute("data-listening-name"));
            } : null;
            span.onkeydown = show ? function (event) {
                event = event || window.event;
                if (songKeyIs(event, "Enter", 13) || songKeyIs(event, " ", 32)) {
                    if (event.preventDefault) event.preventDefault();
                    stopSongEvent(event);
                    var id = this.getAttribute("data-listening-uid");
                    openListeningSong(listeningByUser[id], this.getAttribute("data-listening-name"));
                }
            } : null;
        }
    }
    function renderOnline(users, allUsers) {
        onlineUsers = users || [];
        mentionableUsers = allUsers || onlineUsers;
        listeningByUser = {};
        var listenIndex;
        for (listenIndex = 0; listenIndex < onlineUsers.length; listenIndex++) {
            var onlineSong = onlineUsers[listenIndex].listening_info;
            if (onlineSong && onlineSong.title) listeningByUser[String(onlineUsers[listenIndex].id)] = onlineSong;
            else if (onlineUsers[listenIndex].listening) listeningByUser[String(onlineUsers[listenIndex].id)] = onlineUsers[listenIndex].listening;
        }
        refreshListening();
        var box = byId("chat-online-list"); box.innerHTML = "";
        var onlineCount = byId("chat-online-count");
        if (onlineCount) onlineCount.textContent = String(onlineUsers.length);
        if (!onlineUsers.length) { text(box, "Nobody online"); updateMentionSuggestions(); return; }
        var i;
        for (i = 0; i < onlineUsers.length; i++) {
            var row = elem("button", "chat-online-user"); row.type = "button";
            row.setAttribute("aria-label", "Open " + onlineUsers[i].name + " profile");
            row.onclick = (function (personId) { return function () { openUserProfile(personId); }; })(onlineUsers[i].id);
            row.appendChild(elem("span", "chat-online-dot", ""));
            if (onlineUsers[i].avatar_url) {
                var onlineAvatar = document.createElement("img"); onlineAvatar.className = "chat-avatar chat-avatar-small";
                onlineAvatar.src = onlineUsers[i].avatar_url; onlineAvatar.alt = ""; onlineAvatar.loading = "lazy"; row.appendChild(onlineAvatar);
            }
            var onlineIsHaxCat = isHaxCatUsername(onlineUsers[i].username);
            var onlineHasCustomNameColor = !!onlineUsers[i].name_color_override && /^#[0-9a-f]{6}$/i.test(onlineUsers[i].name_color || "");
            var onlineGold = goldKind(onlineUsers[i]);
            var onlineNameClass = onlineGold ? goldNameClass(onlineGold) : (onlineIsHaxCat ? "chat-haxcat-name" : (onlineUsers[i].is_root && !onlineHasCustomNameColor ? "chat-root-name" : ""));
            var onlineName = elem("span", "chat-online-name " + onlineNameClass, onlineUsers[i].name);
            setRootNameGlowText(onlineName, onlineUsers[i].name, !onlineIsHaxCat && onlineUsers[i].is_root && !onlineHasCustomNameColor);
            setGoldText(onlineName, onlineUsers[i].name, onlineGold);
            if (!onlineGold && !onlineIsHaxCat && (!onlineUsers[i].is_root || onlineHasCustomNameColor) && /^#[0-9a-f]{6}$/i.test(onlineUsers[i].name_color || "")) onlineName.style.color = onlineUsers[i].name_color;
            row.appendChild(onlineName);
            var onlineRoles = onlineUsers[i].roles || [];
            if (onlineRoles.length) row.appendChild(renderRoleList(onlineRoles, true));
            if (onlineUsers[i].listening) {
                var onlineSong = onlineUsers[i].listening_info && onlineUsers[i].listening_info.title ? onlineUsers[i].listening_info : onlineUsers[i].listening;
                var onlineTitle = typeof onlineSong === "string" ? onlineSong : onlineSong.title;
                var onlineListening = elem("span", "chat-online-listening", "\u266a " + onlineTitle);
                onlineListening.title = "Listening to " + onlineTitle + " · Open song details";
                onlineListening.setAttribute("role", "button");
                onlineListening.setAttribute("tabindex", "0");
                onlineListening.setAttribute("aria-label", "Show song details for " + onlineTitle);
                onlineListening.onclick = (function (song, personName) { return function (event) {
                    event = event || window.event;
                    stopSongEvent(event);
                    openListeningSong(song, personName);
                }; })(onlineSong, onlineUsers[i].name);
                onlineListening.onkeydown = (function (song, personName) { return function (event) {
                    event = event || window.event;
                    if (songKeyIs(event, "Enter", 13) || songKeyIs(event, " ", 32)) {
                        if (event.preventDefault) event.preventDefault();
                        stopSongEvent(event);
                        openListeningSong(song, personName);
                    }
                }; })(onlineSong, onlineUsers[i].name);
                row.appendChild(onlineListening);
            }
            box.appendChild(row);
        }
        updateMentionSuggestions();
    }
    function getMentionContext() {
        var area = byId("chat-compose");
        if (!area || typeof area.selectionStart !== "number") return null;
        var cursor = area.selectionStart;
        var prefix = area.value.substring(0, cursor);
        var at = prefix.lastIndexOf("@");
        if (at < 0) return null;
        var before = at > 0 ? prefix.charAt(at - 1) : "";
        if (before && /[A-Za-z0-9_]/.test(before)) return null;
        var query = prefix.substring(at + 1);
        if (!/^[A-Za-z0-9_]{0,24}$/.test(query)) return null;
        return {start: at, end: cursor, query: query};
    }
    function hideMentionSuggestions() {
        var panel = byId("chat-mention-suggestions");
        if (panel) panel.style.display = "none";
        mentionMatches = [];
        mentionContextValue = null;
        mentionActiveIndex = 0;
    }
    function setMentionActive(index) {
        var panel = byId("chat-mention-suggestions"), children, i;
        if (!panel || !mentionMatches.length) return;
        mentionActiveIndex = (index + mentionMatches.length) % mentionMatches.length;
        children = panel.getElementsByTagName("button");
        for (i = 0; i < children.length; i++) {
            children[i].className = i === mentionActiveIndex ? "chat-mention-suggestion active" : "chat-mention-suggestion";
            children[i].setAttribute("aria-selected", i === mentionActiveIndex ? "true" : "false");
        }
    }
    function chooseMention(user) {
        var area = byId("chat-compose"), context = getMentionContext();
        if (!area || !context || !user || !user.name) { hideMentionSuggestions(); return; }
        var mention = "@" + String(user.username || user.name) + " ";
        var value = area.value;
        area.value = value.substring(0, context.start) + mention + value.substring(context.end);
        var cursor = context.start + mention.length;
        area.focus();
        if (area.setSelectionRange) area.setSelectionRange(cursor, cursor);
        hideMentionSuggestions();
    }
    /* Path suggestions. Absolute paths may contain spaces (see pathLookupText), so every "/" that
       starts a word on the current line is a candidate start; the longest candidate is asked first
       and shorter ones are tried when it has no matches. Relative paths stay a single word. */
    function getPathSuggestionContexts() {
        var area = byId("chat-compose");
        if (!area || typeof area.selectionStart !== "number") return [];
        var cursor = area.selectionStart;
        var before = area.value.substring(0, cursor);
        var lineStart = before.lastIndexOf("\n") + 1;
        var line = before.substring(lineStart);
        var tail = /^[^\s<>]*/.exec(area.value.substring(cursor))[0];
        var found = [], starts = [], re = /(?:^|[\s([{<])\//g, m, i, query, words;
        while ((m = re.exec(line)) !== null) {
            starts.push(m.index + m[0].length - 1);
        }
        for (i = Math.max(0, starts.length - 4); i < starts.length; i++) {
            query = line.substring(starts[i]);
            words = query.split(/\s+/).length;
            if (query.length > 512 || words > 16 || query.indexOf("//") === 0) continue;
            found.push({start: lineStart + starts[i], end: cursor + tail.length, query: query});
        }
        {
            /* Single-word fallback, including relative paths such as docs/notes. */
            var match = /(?:^|[\s([{<])((?:\/|[A-Za-z0-9_.-]+\/)[^\s<>]*)$/.exec(before);
            if (match && match[1] && !/^https?:\/\//i.test(match[1]) && match[1].length <= 512) {
                var singleStart = match.index + match[0].length - match[1].length;
                var dup = false;
                for (i = 0; i < found.length; i++) if (found[i].start === singleStart) dup = true;
                if (!dup) found.push({start: singleStart, end: cursor + tail.length, query: match[1]});
            }
        }
        found.sort(function (a, b) { return b.query.length - a.query.length; });
        return found;
    }
    function getPathSuggestionContext() {
        var contexts = getPathSuggestionContexts();
        return contexts.length ? contexts[0] : null;
    }
    function hidePathSuggestions(dismissCurrent) {
        var panel = byId("chat-path-suggestions");
        if (dismissCurrent) {
            var currentContext = getPathSuggestionContext();
            pathSuggestionDismissedQuery = currentContext ? currentContext.query : null;
        } else { pathSuggestionDismissedQuery = null; }
        if (panel) panel.style.display = "none";
        pathSuggestionSequence++;
        if (pathSuggestionTimer) { window.clearTimeout(pathSuggestionTimer); pathSuggestionTimer = null; }
        if (pathSuggestionRequest) { try { pathSuggestionRequest.abort(); } catch (ignorePathAbort) {} pathSuggestionRequest = null; }
        pathMatches = [];
        pathSuggestionContextValue = null;
        pathSuggestionQuery = null;
        pathActiveIndex = 0;
    }
    function setPathActive(index) {
        var panel = byId("chat-path-suggestions"), children, i;
        if (!panel || !pathMatches.length) return;
        pathActiveIndex = (index + pathMatches.length) % pathMatches.length;
        children = panel.getElementsByTagName("button");
        for (i = 0; i < children.length; i++) {
            children[i].className = i === pathActiveIndex ? "chat-mention-suggestion chat-path-suggestion active" : "chat-mention-suggestion chat-path-suggestion";
            children[i].setAttribute("aria-selected", i === pathActiveIndex ? "true" : "false");
        }
    }
    function choosePathSuggestion(item) {
        var area = byId("chat-compose"), context = pathSuggestionContextValue;
        if (!area || !context || !item || !item.value) { hidePathSuggestions(); return; }
        if (area.value.substring(context.start, context.start + context.query.length) !== context.query) {
            context = getPathSuggestionContext();   /* the text moved since the list was drawn */
            if (!context) { hidePathSuggestions(); return; }
        }
        var selected = String(item.value), suffix = String(item.label || "") === "Folder" ? "" : " ";
        var value = area.value;
        area.value = value.substring(0, context.start) + selected + suffix + value.substring(context.end);
        var cursor = context.start + selected.length + suffix.length;
        area.focus();
        if (area.setSelectionRange) area.setSelectionRange(cursor, cursor);
        hidePathSuggestions();
    }
    function renderPathSuggestions(panel, rows, context) {
        pathMatches = rows;
        pathSuggestionContextValue = context;
        if (!rows.length) { panel.style.display = "none"; return; }
        pathActiveIndex = Math.min(pathActiveIndex, rows.length - 1);
        panel.innerHTML = "";
        for (var i = 0; i < rows.length; i++) (function (item, index) {
            var button = elem("button", index === pathActiveIndex ? "chat-mention-suggestion chat-path-suggestion active" : "chat-mention-suggestion chat-path-suggestion");
            button.type = "button";
            button.appendChild(elem("span", "chat-mention-suggestion-name", String(item.value || "")));
            button.appendChild(elem("span", "chat-path-suggestion-type", String(item.label || "File")));
            button.setAttribute("role", "option");
            button.setAttribute("aria-selected", index === pathActiveIndex ? "true" : "false");
            if (button.addEventListener) button.addEventListener("mousedown", function (event) {
                event = event || window.event;
                if (event && event.preventDefault) event.preventDefault();
            }, false);
            button.onclick = function (event) {
                event = event || window.event;
                if (event && event.preventDefault) event.preventDefault();
                choosePathSuggestion(item);
                return false;
            };
            panel.appendChild(button);
        }(rows[i], i));
        panel.style.display = "block";
    }
    function requestPathSuggestions(panel, contexts, index, sequence, key) {
        var context = contexts[index];
        pathSuggestionRequest = xhr("GET", "/hyperlinks/suggest?q=" + encodeURIComponent(context.query), null, function (code, data) {
            if (sequence !== pathSuggestionSequence || pathSuggestionQuery !== key) return;
            pathSuggestionRequest = null;
            var current = getPathSuggestionContext();
            if (!current || current.query !== key) return;
            var rows = code >= 200 && code < 300 && data && Object.prototype.toString.call(data) === "[object Array]" ? data.slice(0, 8) : [];
            if (!rows.length && index + 1 < contexts.length) { requestPathSuggestions(panel, contexts, index + 1, sequence, key); return; }
            renderPathSuggestions(panel, rows, context);
        });
    }
    function updatePathSuggestions() {
        var panel = byId("chat-path-suggestions"), contexts = getPathSuggestionContexts(), context = contexts.length ? contexts[0] : null;
        if (!panel || !context) { hidePathSuggestions(); return; }
        pathSuggestionContextValue = context;
        if (pathSuggestionDismissedQuery === context.query) return;
        if (pathSuggestionDismissedQuery !== context.query) pathSuggestionDismissedQuery = null;
        if (pathSuggestionQuery === context.query) return;
        pathSuggestionQuery = context.query;
        pathMatches = [];
        pathActiveIndex = 0;
        panel.innerHTML = "";
        panel.style.display = "none";
        var sequence = ++pathSuggestionSequence, key = context.query;
        if (pathSuggestionTimer) window.clearTimeout(pathSuggestionTimer);
        if (pathSuggestionRequest) { try { pathSuggestionRequest.abort(); } catch (ignorePathAbort) {} pathSuggestionRequest = null; }
        pathSuggestionTimer = window.setTimeout(function () {
            pathSuggestionTimer = null;
            requestPathSuggestions(panel, contexts, 0, sequence, key);
        }, 110);
    }
    function updateMentionSuggestions() {
        var panel = byId("chat-mention-suggestions"), context = getMentionContext();
        if (!panel) { hideMentionSuggestions(); hidePathSuggestions(); return; }
        if (!context) { hideMentionSuggestions(); updatePathSuggestions(); return; }
        hidePathSuggestions();
        var needle = context.query.toLowerCase(), matches = [], i, name;
        /* Broadcast choices are explicit so users can see their effect before sending. */
        if ("all".indexOf(needle) === 0) matches.push({name:"all", special:true, online:false});
        if ("everyone".indexOf(needle) === 0) matches.push({name:"everyone", special:true, online:false});
        for (i = 0; i < mentionableUsers.length; i++) {
            name = String(mentionableUsers[i].name || "");
            var handle = String(mentionableUsers[i].username || name);
            if (!name || handle.toLowerCase() === currentChatUsername ||
                (name.toLowerCase().indexOf(needle) !== 0 && handle.toLowerCase().indexOf(needle) !== 0)) continue;
            matches.push(mentionableUsers[i]);
            if (matches.length >= 8) break;
        }
        if (!matches.length) { hideMentionSuggestions(); return; }
        mentionMatches = matches;
        mentionContextValue = context;
        mentionActiveIndex = Math.min(mentionActiveIndex, matches.length - 1);
        panel.innerHTML = "";
        for (i = 0; i < matches.length; i++) (function (user, index) {
            var button = elem("button", index === mentionActiveIndex ? "chat-mention-suggestion active" : "chat-mention-suggestion");
            var label = elem("span", "chat-mention-suggestion-name", "@" + (user.username || user.name) + (user.username && user.name !== user.username ? " (" + user.name + ")" : ""));
            var hint = user.special ? "Ping everyone in this chat" : (user.online ? "online" : "offline · queued for next visit");
            button.type = "button";
            button.appendChild(label);
            button.appendChild(elem("span", "chat-mention-suggestion-status" + (user.special ? " broadcast" : (user.online ? " online" : " offline")), hint));
            button.setAttribute("role", "option");
            button.setAttribute("aria-selected", index === mentionActiveIndex ? "true" : "false");
            button.onclick = function (event) {
                event = event || window.event;
                if (event && event.preventDefault) event.preventDefault();
                chooseMention(user);
                return false;
            };
            panel.appendChild(button);
        }(matches[i], i));
        panel.style.display = "block";
    }
    function setPendingFile(file) {
        if (file) pendingFiles.push(file);
        renderPendingFiles();
    }
    function renderPendingFiles() {
        var box = byId("chat-pending-file");
        box.innerHTML = "";
        if (!pendingFiles.length) { box.style.display = "none"; return; }
        box.style.display = "block";
        pendingFiles.forEach(function (pending, index) {
            var row = elem("div", "chat-pending-file-row");
            text(row, "[attachment: " + pending.name + "]");
            var remove = elem("button", "chat-pending-file-remove", "×");
            remove.type = "button"; remove.setAttribute("aria-label", "Remove " + pending.name);
            remove.onclick = function () { pendingFiles.splice(index, 1); renderPendingFiles(); };
            row.appendChild(remove); box.appendChild(row);
        });
    }
    var pendingFiles = [];
    function renderServerFiles(files) {
        var box = byId("chat-server-file-list"); box.innerHTML = "";
        if (!files.length) { text(box, "No matching files."); return; }
        var i;
        for (i = 0; i < files.length; i++) (function (file) {
            var row = elem("div", "chat-server-file-row"), pick = elem("button", "", "Attach");
            row.appendChild(elem("span", "", file.path + " · " + file.size + " bytes"));
            pick.type = "button"; pick.onclick = function () {
                xhr("POST", "/chat/attach-server-file", encode({csrf: csrf, path: file.path}), function (code, data) {
                    if (code >= 200 && code < 300 && data && data.ok) {
                        setPendingFile(data.file); closeChatUtilityPanel("chat-server-picker"); status("File attached. Add a message or send it now.");
                    } else status(data && data.error ? data.error : "Unable to attach file.");
                });
            };
            row.appendChild(pick); box.appendChild(row);
        }(files[i]));
    }
    function loadServerFiles(search) {
        if (typeof search === "string") byId("chat-server-search").value = search;
        var query = byId("chat-server-search").value || "";
        xhr("GET", "/chat/server-files?q=" + encodeURIComponent(query), null, function (code, data) {
            if (code === 200 && data && data.ok) renderServerFiles(data.files || []);
            else status("Unable to load Filed server files.");
        });
    }
    function status(message) { var target = byId("chat-status"); target.innerHTML = ""; text(target, message); }
    var customEmojiItems = [];
    var customEmojiSignature = "";
    var emojiPickerInitialized = false;
    var emojiCategory = "Recent";
    var emojiLimit = 240;
    var emojiActionMode = "compose";
    var reactionTargetId = null;
    var recentEmojiStorageKey = "nasdrive-chat-recent-reactions";
    var recentReactionEmojis = [];
    try {
        var savedRecent = JSON.parse(window.localStorage.getItem(recentEmojiStorageKey) || "[]");
        if (savedRecent && Object.prototype.toString.call(savedRecent) === "[object Array]") recentReactionEmojis = savedRecent.slice(0, 36);
    } catch (ignoreRecent) {}
    function rememberRecentReaction(value) {
        var filtered = [], i;
        for (i = 0; i < recentReactionEmojis.length; i++) if (recentReactionEmojis[i] !== value) filtered.push(recentReactionEmojis[i]);
        recentReactionEmojis = [value].concat(filtered).slice(0, 36);
        try { window.localStorage.setItem(recentEmojiStorageKey, JSON.stringify(recentReactionEmojis)); } catch (ignoreSaveRecent) {}
    }
    function renderReactionBar(message) {
        var reactionMap = message.reactions || {}, reactionKeys = [], own = message.my_reactions || [];
        var reactionKey, i;
        function ownsReaction(value) {
            for (var ownIndex = 0; ownIndex < own.length; ownIndex++) if (own[ownIndex] === value) return true;
            return false;
        }
        for (reactionKey in reactionMap) if (Object.prototype.hasOwnProperty.call(reactionMap, reactionKey)) reactionKeys.push(reactionKey);
        reactionKeys.sort();
        if (!reactionKeys.length) return null;
        var reactionWrap = elem("span", "chat-reactions");
        for (i = 0; i < reactionKeys.length; i++) (function (emoji) {
            var isMine = ownsReaction(emoji);
            var reaction = elem("button", "chat-reaction-text chat-reaction-button" + (isMine ? " chat-reaction-mine" : ""));
            var count = elem("span", "chat-reaction-count", String(reactionMap[emoji]));
            reaction.type = "button";
            reaction.title = isMine ? "Remove your reaction" : "Add your reaction";
            reaction.setAttribute("aria-pressed", isMine ? "true" : "false");
            if (/^:[a-z][a-z0-9_]{1,23}:$/.test(emoji) && customEmoji[emoji.substring(1, emoji.length - 1)]) {
                var reactionImage = document.createElement("img");
                reactionImage.src = customEmoji[emoji.substring(1, emoji.length - 1)];
                reactionImage.alt = emoji; reactionImage.className = "chat-custom-emoji"; reaction.appendChild(reactionImage);
            } else { text(reaction, emoji); }
            text(reaction, " "); reaction.appendChild(count);
            reaction.onclick = function (event) {
                if (event && event.preventDefault) event.preventDefault();
                if (event && event.stopPropagation) event.stopPropagation();
                if (reaction.disabled) return false;
                reaction.disabled = true;
                xhr("POST", "/chat/react", encode({csrf: csrf, message_id: message.id, emoji: emoji}), function (code, data) {
                    reaction.disabled = false;
                    if (code >= 200 && code < 300 && data && data.ok) {
                        rememberRecentReaction(emoji);
                        setReactionState(message, emoji);
                    } else status(data && data.error ? data.error : "Unable to update reaction.");
                });
                return false;
            };
            reactionWrap.appendChild(reaction);
        }(reactionKeys[i]));
        return reactionWrap;
    }
    function setReactionState(message, emoji) {
        if (!message) return;
        var reactions = message.reactions || {}, mine = message.my_reactions || [];
        var ownIndex = -1, i, count = parseInt(reactions[emoji] || 0, 10);
        for (i = 0; i < mine.length; i++) if (mine[i] === emoji) { ownIndex = i; break; }
        if (ownIndex >= 0) { mine.splice(ownIndex, 1); count = Math.max(0, count - 1); }
        else { mine.push(emoji); count += 1; }
        if (count > 0) reactions[emoji] = count;
        else delete reactions[emoji];
        message.reactions = reactions; message.my_reactions = mine;
        var item = byId("chat-message-" + message.id);
        if (!item) return;
        var previous = item.querySelector ? item.querySelector(".chat-reactions") : null;
        if (previous && previous.parentNode) previous.parentNode.removeChild(previous);
        var updated = renderReactionBar(message);
        if (updated) item.appendChild(updated);
    }
    function submitReaction(messageId, emoji) {
        if (!messageId || !emoji) return;
        rememberRecentReaction(emoji);
        xhr("POST", "/chat/react", encode({csrf: csrf, message_id: messageId, emoji: emoji}), function (code, data) {
            if (code >= 200 && code < 300 && data && data.ok) setReactionState(messagesById[String(messageId)], emoji);
            else status(data && data.error ? data.error : "Unable to add reaction.");
        });
    }
    function showReactionPicker(message) {
        emojiActionMode = "reaction"; reactionTargetId = message.id;
        byId("chat-emoji-mode-label").textContent = "React to " + message.sender;
        openChatUtilityPanel("chat-emoji-picker");
        byId("chat-emoji-search").value = "";
        emojiCategory = recentReactionEmojis.length ? "Recent" : "All";
        emojiLimit = 240;
        var buttons = byId("chat-emoji-categories").getElementsByTagName("button"), i;
        for (i = 0; i < buttons.length; i++) buttons[i].className = (buttons[i].getAttribute("data-category") || "All") === emojiCategory ? "active" : "";
        updateEmojiGrid();
        byId("chat-emoji-search").focus();
    }
    function addEmojiButton(grid, value, name, shortcode, url) {
        var button = document.createElement("button"); button.type = "button";
        button.className = "chat-emoji-choice"; button.title = name || value;
        if (url) {
            var image = document.createElement("img"); image.src = url; image.alt = shortcode; image.className = "chat-custom-emoji"; button.appendChild(image);
        } else { text(button, value); }
        button.onclick = function () {
            var chosen = shortcode ? ":" + shortcode + ":" : value;
            if (emojiActionMode === "reaction" && reactionTargetId) {
                var targetId = reactionTargetId;
                closeChatUtilityPanel("chat-emoji-picker"); emojiActionMode = "compose"; reactionTargetId = null;
                submitReaction(targetId, chosen);
            } else { insertText(chosen); }
        };
        grid.appendChild(button);
    }
    function updateEmojiGrid() {
        var grid = byId("chat-emoji-grid"), query = (byId("chat-emoji-search").value || "").toLowerCase(), matches = [], i, item;
        grid.innerHTML = "";
        if (emojiCategory === "Recent") {
            for (i = 0; i < recentReactionEmojis.length; i++) {
                var recent = recentReactionEmojis[i], recentCode = recent.charAt(0) === ":" && recent.charAt(recent.length - 1) === ":" ? recent.substring(1, recent.length - 1) : "";
                var recentCustom = null, j;
                if (recentCode) {
                    for (j = 0; j < customEmojiItems.length; j++) if (customEmojiItems[j].code === recentCode) { recentCustom = customEmojiItems[j]; break; }
                }
                if (recentCustom) matches.push({custom: recentCustom});
                else {
                    var recentBuiltin = null;
                    for (j = 0; j < builtins.length; j++) if (builtins[j][0] === recent) { recentBuiltin = builtins[j]; break; }
                    matches.push({builtin: recentBuiltin || [recent, recent, "Recent"]});
                }
            }
            if (query) {
                var recentFiltered = [];
                for (i = 0; i < matches.length; i++) {
                    var recentEntry = matches[i];
                    if (recentEntry.custom) {
                        if (recentEntry.custom.code.toLowerCase().indexOf(query) >= 0) recentFiltered.push(recentEntry);
                    } else if (recentEntry.builtin[1].toLowerCase().indexOf(query) >= 0 || recentEntry.builtin[0].toLowerCase().indexOf(query) >= 0) {
                        recentFiltered.push(recentEntry);
                    }
                }
                matches = recentFiltered;
            }
        }
        if (emojiCategory === "All" || emojiCategory === "Custom") {
            for (i = 0; i < customEmojiItems.length; i++) {
                item = customEmojiItems[i];
                if (!query || item.code.toLowerCase().indexOf(query) >= 0) matches.push({custom: item});
            }
        }
        if (emojiCategory !== "Custom" && emojiCategory !== "Recent") {
            for (i = 0; i < builtins.length; i++) {
                item = builtins[i];
                if (emojiCategory !== "All" && item[2] !== emojiCategory) continue;
                if (query && item[1].indexOf(query) < 0 && item[0].indexOf(query) < 0) continue;
                matches.push({builtin: item});
            }
        }
        var count = Math.min(matches.length, emojiLimit);
        if (!count && emojiCategory === "Recent") { grid.appendChild(elem("div", "chat-emoji-empty", "No recent reactions yet. Pick an emoji from All.")); }
        for (i = 0; i < count; i++) {
            if (matches[i].custom) {
                item = matches[i].custom;
                var customWrap = elem("div", "chat-emoji-item");
                addEmojiButton(customWrap, "", ":" + item.code + ":", item.code, item.url);
                if (item.can_edit) {
                    var editEmoji = elem("button", "chat-emoji-edit", "Edit image");
                    editEmoji.type = "button"; editEmoji.title = "Edit image"; editEmoji.setAttribute("aria-label", "Edit image for :" + item.code + ":");
                    editEmoji.onclick = (function (emojiItem) { return function (event) {
                        if (event && event.preventDefault) event.preventDefault();
                        if (event && event.stopPropagation) event.stopPropagation();
                        beginEmojiImageEdit(emojiItem);
                        return false;
                    }; }(item));
                    customWrap.appendChild(editEmoji);
                }
                grid.appendChild(customWrap);
            } else {
                item = matches[i].builtin;
                addEmojiButton(grid, item[0], item[1], "", "");
            }
        }
        if (matches.length > count) {
            var more = elem("button", "chat-emoji-more", "Load more (" + (matches.length - count) + ")");
            more.type = "button"; more.onclick = function () { emojiLimit += 240; updateEmojiGrid(); };
            grid.appendChild(more);
        }
    }
    function renderEmojiPicker(emojis) {
        var signature = [], i;
        for (i = 0; i < emojis.length; i++) signature.push(emojis[i].code + "=" + emojis[i].url + "=" + (emojis[i].can_edit ? "1" : "0"));
        signature = signature.join("|");
        if (emojiPickerInitialized && signature === customEmojiSignature) return;
        emojiPickerInitialized = true; customEmojiSignature = signature; customEmoji = {}; customEmojiItems = emojis.slice(0);
        for (i = 0; i < emojis.length; i++) customEmoji[emojis[i].code] = emojis[i].url;
        updateEmojiGrid();
    }
    var searchBox = byId("chat-emoji-search");
    searchBox.onkeyup = searchBox.oninput = function () { emojiLimit = 240; updateEmojiGrid(); };
    var categoryButtons = document.getElementById("chat-emoji-categories").getElementsByTagName("button");
    for (var categoryIndex = 0; categoryIndex < categoryButtons.length; categoryIndex++) (function (button) {
        button.onclick = function () {
            emojiCategory = button.getAttribute("data-category") || "All"; emojiLimit = 240;
            for (var j = 0; j < categoryButtons.length; j++) categoryButtons[j].className = categoryButtons[j] === button ? "active" : "";
            updateEmojiGrid();
        };
    }(categoryButtons[categoryIndex]));
    function insertText(value) {
        var area = byId("chat-compose");
        var start = typeof area.selectionStart === "number" ? area.selectionStart : area.value.length;
        var end = typeof area.selectionEnd === "number" ? area.selectionEnd : start;
        area.value = area.value.substring(0, start) + value + area.value.substring(end); area.focus();
        if (area.setSelectionRange) area.setSelectionRange(start + value.length, start + value.length);
        updateMentionSuggestions();
        updateChatTyping();
    }
    function updateOlderButton(show) {
        // History is loaded automatically; this name is retained for compatibility.
        olderHasMore = !!show;
    }
    function ensureHistorySentinel() {
        var box = byId("chat-messages");
        if (!box) return null;
        var sentinel = byId("chat-history-sentinel");
        if (!sentinel || sentinel.parentNode !== box) {
            sentinel = elem("div", "chat-history-sentinel");
            sentinel.id = "chat-history-sentinel";
            sentinel.setAttribute("aria-hidden", "true");
            if (box.firstChild) box.insertBefore(sentinel, box.firstChild);
            else box.appendChild(sentinel);
        }
        var loading = byId("chat-history-loading");
        if (!loading || loading.parentNode !== box) {
            loading = elem("div", "chat-history-loading", "Loading older messages...");
            loading.id = "chat-history-loading";
            loading.setAttribute("role", "status");
            loading.setAttribute("aria-live", "polite");
            loading.style.display = "none";
            if (sentinel.nextSibling) box.insertBefore(loading, sentinel.nextSibling);
            else box.appendChild(loading);
        }
        return sentinel;
    }
    function findHistoryScrollElement(eventTarget) {
        var box = byId("chat-messages");
        var wrap = app.querySelector ? app.querySelector(".chat-transcript-wrap") : null;
        var candidates = [], node;
        // Prefer a scroll event's actual transcript target, but keep the message
        // list ahead of the whole app shell so toolbar wheel events cannot trigger paging.
        if (eventTarget === box) candidates.push(box);
        else if (eventTarget === wrap) candidates.push(wrap);
        if (box) candidates.push(box);
        if (wrap) candidates.push(wrap);
        if (eventTarget === app) candidates.push(app);
        candidates.push(app);
        // Some older mobile browsers scroll the preview row/page rather than the
        // transcript itself. Check ancestors, but never mistake a message child
        // (such as an embedded code block) for the chat's history scroller.
        node = app.parentNode;
        while (node && node !== document && node !== document.body) {
            candidates.push(node);
            node = node.parentNode;
        }
        for (var i = 0; i < candidates.length; i++) {
            var candidate = candidates[i];
            if (candidate && candidate.clientHeight >= 60 && candidate.scrollHeight > candidate.clientHeight + 8) return candidate;
        }
        // If the transcript is shorter than the viewport, still use the message box
        // so the under-filled-history check can fetch another page.
        return box || wrap || app;
    }
    function historyNearTop(eventTarget) {
        var scroller = findHistoryScrollElement(eventTarget);
        if (!scroller) return true;
        var top = Number(scroller.scrollTop || 0);
        var threshold = Math.max(110, Math.min(240, Math.floor((scroller.clientHeight || 0) * 0.3)));
        return top <= threshold;
    }
    function maybeLoadOlderOnScroll(event) {
        var target = event && event.target ? event.target : null;
        if (historyNearTop(target) && olderHasMore && !olderLoading) loadOlderMessages();
    }
    function observeHistorySentinel() {
        var sentinel = ensureHistorySentinel();
        if (!sentinel || !window.IntersectionObserver) return;
        if (historyObserver) historyObserver.disconnect();
        var scrollRoot = findHistoryScrollElement();
        historyObserver = new window.IntersectionObserver(function (entries) {
            for (var i = 0; i < entries.length; i++) {
                if (entries[i].isIntersecting && olderHasMore && !olderLoading) {
                    loadOlderMessages();
                    break;
                }
            }
        }, {root: scrollRoot === app ? null : scrollRoot, rootMargin: "180px 0px 0px 0px", threshold: 0});
        historyObserver.observe(sentinel);
    }
    function loadOlderMessages() {
        if (olderLoading || !oldestId || !olderHasMore) return;
        olderLoading = true;
        var loading = byId("chat-history-loading");
        if (loading) loading.style.display = "block";
        var previousOldestId = oldestId;
        xhr("GET", "/chat/api?path=" + encodeURIComponent(chatPath) + "&older=" + encodeURIComponent(String(oldestId)), null, function (code, data) {
            if (!isCurrentChatInstance()) return;
            olderLoading = false;
            if (loading) loading.style.display = "none";
            if (code !== 200 || !data || !data.ok) {
                // Do not permanently disable history after a temporary network failure.
                status(data && data.error ? data.error : "Unable to load older messages. Scroll up to retry.");
                return;
            }
            var olderMessages = data.messages || [];
            if (olderMessages.length) prependOlderMessages(olderMessages);
            var advanced = oldestId < previousOldestId;
            updateOlderButton(!!data.has_older && advanced && olderMessages.length > 0);
            observeHistorySentinel();
            // If the viewport still has no scrollable content, keep filling it.
            var scroller = findHistoryScrollElement();
            if (olderHasMore && scroller && scroller.scrollHeight <= scroller.clientHeight + 8) {
                window.setTimeout(loadOlderMessages, 60);
            }
        });
    }
    function flushChatTypingState() {
        if (!isCurrentChatInstance() || chatTypingRequestBusy || chatTypingPendingState === null) return;
        var nextState = chatTypingPendingState;
        chatTypingPendingState = null;
        chatTypingRequestBusy = true;
        xhr("POST", "/chat/typing", encode({csrf: csrf, path: chatPath, typing: nextState ? "1" : "0"}), function () {
            chatTypingRequestBusy = false;
            if (chatTypingPendingState !== null) flushChatTypingState();
        });
    }
    function queueChatTypingState(active) {
        chatTypingPendingState = !!active;
        flushChatTypingState();
    }
    function stopChatTyping() {
        if (chatTypingIdleTimer) { window.clearTimeout(chatTypingIdleTimer); chatTypingIdleTimer = null; }
        if (!chatTypingActive) return;
        chatTypingActive = false;
        queueChatTypingState(false);
    }
    function updateChatTyping() {
        var area = byId("chat-compose");
        var hasText = !!(area && area.value.replace(/\s/g, ""));
        if (!hasText) { stopChatTyping(); return; }
        var now = new Date().getTime();
        if (!chatTypingActive) {
            chatTypingActive = true;
            queueChatTypingState(true);
            chatTypingLastSignal = now;
        } else if (now - chatTypingLastSignal >= 1800) {
            queueChatTypingState(true);
            chatTypingLastSignal = now;
        }
        if (chatTypingIdleTimer) window.clearTimeout(chatTypingIdleTimer);
        chatTypingIdleTimer = window.setTimeout(stopChatTyping, 3600);
    }
    function renderTyping(names) {
        var indicator = byId("chat-typing-indicator");
        if (!indicator) return;
        names = names || [];
        var label = "";
        if (names.length === 1) label = names[0] + " is typing...";
        else if (names.length === 2) label = names[0] + " and " + names[1] + " are typing...";
        else if (names.length > 2) label = names.slice(0, 2).join(", ") + " and " + (names.length - 2) + " others are typing...";
        if (indicator.textContent !== label) indicator.textContent = label;
        indicator.style.display = label ? "block" : "none";
    }
    if (chatTypingHeartbeatTimer) window.clearInterval(chatTypingHeartbeatTimer);
    chatTypingHeartbeatTimer = window.setInterval(function () {
        if (!isCurrentChatInstance()) { stopChatInstance(); return; }
        if (chatTypingActive) { queueChatTypingState(true); chatTypingLastSignal = new Date().getTime(); }
    }, 2200);

    function poll(forceScroll) {
        if (!isCurrentChatInstance()) { stopChatInstance(); return; }
        var box = byId("chat-messages");
        if (polling) {
            if (forceScroll) pollRefreshQueued = true;
            return;
        }
        polling = true;
        if (forceScroll) {
            chatCursor = null;
            lastId = 0;
            oldestId = 0;
            messagesById = Object.create(null);
            olderHasMore = false;
        }
        var initial = chatCursor === null;
        var url = "/chat/api?path=" + encodeURIComponent(chatPath);
        if (!initial) url += "&cursor=" + encodeURIComponent(String(chatCursor));
        xhr("GET", url, null, function (code, data) {
            polling = false;
            if (!isCurrentChatInstance()) { stopChatInstance(); return; }
            if (pollRefreshQueued) {
                pollRefreshQueued = false;
                poll(true);
                return;
            }
            if (code !== 200 || !data || !data.ok) { status(data && data.error ? data.error : "Chat connection interrupted. Retrying..."); return; }
            if (initial) {
                box.innerHTML = "";
                lastMessageGroup = null;
                messagesById = Object.create(null);
                renderedMessageIds = Object.create(null);
                ensureHistorySentinel();
                observeHistorySentinel();
            }
            if (data.cursor !== undefined && data.cursor !== null) chatCursor = String(data.cursor);
            renderEmojiPicker(data.emojis || []);
            renderPins(data.pins || [], data.can_pin);
            renderMessages(data.messages || [], forceScroll || initial);
            initialChatLoadComplete = true;
            if (initial && permalinkMessageId === null) permalinkMessageId = readPermalinkMessageId();
            if (initial && permalinkMessageId !== null) schedulePermalinkJump();
            // Never move the history edge forward when a poll returns newer messages.
            if (data.oldest_id && (!oldestId || Number(data.oldest_id) < Number(oldestId))) oldestId = Number(data.oldest_id);
            if (data.has_older !== null && data.has_older !== undefined) updateOlderButton(!!data.has_older);
            observeHistorySentinel();
            var historyScroller = findHistoryScrollElement();
            if (olderHasMore && historyScroller && historyScroller.scrollHeight <= historyScroller.clientHeight + 8) loadOlderMessages();
            renderOnline(data.online || [], data.mentionable_users || data.online || []);
            renderTyping(data.typing || []);
        });
    }
    var transcriptBox = byId("chat-messages");
    var transcriptWrap = app.querySelector ? app.querySelector(".chat-transcript-wrap") : null;
    function isInsideChatTranscript(target) {
        if (!target) return false;
        if (target === transcriptBox || target === transcriptWrap) return true;
        try {
            return !!((transcriptBox && transcriptBox.contains && transcriptBox.contains(target)) ||
                (transcriptWrap && transcriptWrap.contains && transcriptWrap.contains(target)));
        } catch (ignoreTranscriptContains) { return false; }
    }
    function noteManualChatScroll(event) {
        if (isInsideChatTranscript(event && event.target)) manualChatScrollRevision++;
    }
    function noteKeyboardChatScroll(event) {
        event = event || window.event;
        var key = event && (event.key || event.keyCode);
        if (isInsideChatTranscript(event && event.target) &&
                (key === "ArrowUp" || key === "ArrowDown" || key === "PageUp" || key === "PageDown" ||
                 key === "Home" || key === "End" || key === " " || key === 32 || key === 33 || key === 34 ||
                 key === 35 || key === 36 || key === 38 || key === 40)) manualChatScrollRevision++;
    }
    if (app.addEventListener) {
        app.addEventListener("wheel", noteManualChatScroll, true);
        app.addEventListener("touchmove", noteManualChatScroll, true);
        app.addEventListener("keydown", noteKeyboardChatScroll, true);
    }
    function wheelHistoryFallback(event) {
        event = event || window.event;
        var delta = event ? (event.deltaY !== undefined ? event.deltaY : (event.wheelDelta !== undefined ? -event.wheelDelta : event.detail || 0)) : 0;
        if (delta < 0 && historyNearTop(event && event.target) && olderHasMore && !olderLoading) loadOlderMessages();
    }
    function touchHistoryStart(event) {
        var touch = event && event.touches && event.touches.length ? event.touches[0] : null;
        historyTouchY = touch ? touch.clientY : null;
    }
    function touchHistoryMove(event) {
        var touch = event && event.touches && event.touches.length ? event.touches[0] : null;
        if (!touch) return;
        var y = touch.clientY;
        if (historyTouchY !== null && y > historyTouchY + 3 && historyNearTop(event.target) && olderHasMore && !olderLoading) loadOlderMessages();
        historyTouchY = y;
    }
    ensureHistorySentinel();
    observeHistorySentinel();
    if (transcriptBox && transcriptBox.addEventListener) transcriptBox.addEventListener("scroll", maybeLoadOlderOnScroll, false);
    else if (transcriptBox && transcriptBox.attachEvent) transcriptBox.attachEvent("onscroll", maybeLoadOlderOnScroll);
    if (transcriptWrap && transcriptWrap.addEventListener) transcriptWrap.addEventListener("scroll", maybeLoadOlderOnScroll, false);
    if (app.addEventListener) {
        app.addEventListener("scroll", maybeLoadOlderOnScroll, true);
        app.addEventListener("wheel", wheelHistoryFallback, true);
        app.addEventListener("mousewheel", wheelHistoryFallback, true);
        app.addEventListener("DOMMouseScroll", wheelHistoryFallback, true);
        app.addEventListener("touchstart", touchHistoryStart, true);
        app.addEventListener("touchmove", touchHistoryMove, true);
    }
    function commandNotice(message) { status(message || " "); }
    function sendMessage() {
        var area = byId("chat-compose"), body = area.value;
        if (!body.replace(/\s/g, "") && !pendingFiles.length) return;
        hideMentionSuggestions();
        hidePathSuggestions();
        stopChatTyping();
        xhr("POST", "/chat/send", encode({csrf: csrf, body: body, reply_to: replyTarget ? replyTarget.id : "", file_ids: pendingFiles.map(function (file) { return file.id; }).join(",")}), function (code, data) {
            if (code >= 200 && code < 300 && data && data.ok) { area.value = ""; pendingFiles = []; renderPendingFiles(); showReplyBanner(null); status(" "); poll(true); }
            else { status(data && data.error ? data.error : "Unable to send message."); updateChatTyping(); }
        });
    }
    byId("chat-send").onclick = sendMessage;
    byId("chat-attach-button").onclick = function () { byId("chat-file-input").click(); };
    byId("chat-online-toggle").onclick = function () { toggleChatUtilityPanel("chat-online"); };
    var uploadSearchState = { offset: 0, total: 0, loaded: false };
    function uploadSearchSize(bytes) {
        bytes = Number(bytes) || 0;
        if (bytes < 1024) return bytes + " B";
        if (bytes < 1048576) return (bytes / 1024).toFixed(1) + " KiB";
        return (bytes / 1048576).toFixed(1) + " MiB";
    }
    function uploadSearchResultNode(item) {
        var row = elem("div", "chat-upload-search-result");
        var kindLabel = item.type === "image" ? "image" : (item.type === "video" ? "video" : "doc");
        var meta = elem("span", "chat-upload-search-result-meta",
            kindLabel + " · " + uploadSearchSize(item.size) + " · " + (item.uploader || "?"));
        var name = elem("a", "chat-upload-search-result-name", item.name || "(unnamed)");
        name.href = "/chat?msg=" + encodeURIComponent(item.message_id || "");
        name.target = "_blank";
        name.rel = "noopener";
        row.appendChild(name);
        row.appendChild(meta);
        if (item.message_sender || item.message_body) {
            var note = elem("div", "chat-upload-search-result-note",
                (item.message_sender ? item.message_sender + ": " : "") + (item.message_body || ""));
            row.appendChild(note);
        }
        return row;
    }
    function renderUploadSearchResults(data, append) {
        var results = byId("chat-upload-search-results");
        var status = byId("chat-upload-search-status");
        var more = byId("chat-upload-search-more");
        if (!results || !status) return;
        uploadSearchState.total = data.total || 0;
        uploadSearchState.offset = data.offset || 0;
        uploadSearchState.loaded = true;
        var list = data.results || [];
        if (!append) results.innerHTML = "";
        var i;
        for (i = 0; i < list.length; i++) results.appendChild(uploadSearchResultNode(list[i]));
        status.textContent = list.length ? "" : "No uploaded files matched.";
        if (more) {
            var shown = uploadSearchState.offset + list.length;
            more.style.display = shown < uploadSearchState.total ? "block" : "none";
            more.textContent = "Show more (" + uploadSearchState.total + " total)";
        }
    }
    function runUploadSearch(resetOffset) {
        var query = byId("chat-upload-search-query");
        var uploader = byId("chat-upload-search-uploader");
        var type = byId("chat-upload-search-type");
        var status = byId("chat-upload-search-status");
        var offset = resetOffset ? 0 : uploadSearchState.offset;
        if (status) status.textContent = "Searching…";
        xhr("GET", "/chat/upload-search?" + encode({
            q: query && query.value ? query.value : "",
            uploader: uploader && uploader.value ? uploader.value : "",
            type: type && type.value ? type.value : "all",
            offset: offset}), null, function (code, data) {
            if (code >= 200 && code < 300 && data && data.ok) {
                renderUploadSearchResults(data, !resetOffset);
                fillUploadSearchUploaders(data.uploaders || []);
            } else {
                if (status) status.textContent = (data && data.error) || "Search failed.";
            }
        });
    }
    function fillUploadSearchUploaders(uploaders) {
        var select = byId("chat-upload-search-uploader");
        if (!select || !uploaders.length) return;
        var current = select.value;
        select.innerHTML = "";
        select.appendChild(elem("option", "", "All uploaders"));
        select.options[0].value = "";
        var i;
        for (i = 0; i < uploaders.length; i++) {
            var option = elem("option", "", uploaders[i]);
            option.value = uploaders[i];
            select.appendChild(option);
        }
        select.value = current;
    }
    function openUploadSearch() {
        var panel = byId("chat-upload-search");
        if (!panel) return;
        if (panel.style.display !== "block") toggleChatUtilityPanel("chat-upload-search");
        if (!uploadSearchState.loaded) runUploadSearch(true);
    }
    var searchToggleButton = byId("chat-search-toggle");
    if (searchToggleButton) searchToggleButton.onclick = function () {
        var panel = byId("chat-upload-search");
        if (panel && panel.style.display === "block") toggleChatUtilityPanel("chat-upload-search");
        else openUploadSearch();
    };
    var searchGoButton = byId("chat-upload-search-go");
    if (searchGoButton) searchGoButton.onclick = function () { runUploadSearch(true); };
    var searchQueryInput = byId("chat-upload-search-query");
    if (searchQueryInput) searchQueryInput.onkeydown = function (event) {
        if (event.key === "Enter") { event.preventDefault(); runUploadSearch(true); }
    };
    var searchUploaderSelect = byId("chat-upload-search-uploader");
    if (searchUploaderSelect) searchUploaderSelect.onchange = function () { runUploadSearch(true); };
    var searchTypeSelect = byId("chat-upload-search-type");
    if (searchTypeSelect) searchTypeSelect.onchange = function () { runUploadSearch(true); };
    var searchMoreButton = byId("chat-upload-search-more");
    if (searchMoreButton) searchMoreButton.onclick = function () { runUploadSearch(false); };
    var searchCloseButton = byId("chat-upload-search-close");
    if (searchCloseButton) searchCloseButton.onclick = function () { toggleChatUtilityPanel("chat-upload-search"); };
    byId("chat-compose").oninput = function () { updateMentionSuggestions(); updateChatTyping(); };
    byId("chat-compose").onkeyup = updateMentionSuggestions;
    byId("chat-compose").onblur = function () {
        stopChatTyping();
        window.setTimeout(function () {
            var mentionPanel = byId("chat-mention-suggestions");
            var pathPanel = byId("chat-path-suggestions");
            if (mentionPanel && mentionPanel.style.display === "block" && document.activeElement !== mentionPanel) hideMentionSuggestions();
            if (pathPanel && pathPanel.style.display === "block" && document.activeElement !== pathPanel) hidePathSuggestions();
        }, 140);
    };
    if (document.addEventListener) {
        document.addEventListener("visibilitychange", function () {
            if (document.hidden) stopChatTyping();
        }, false);
    }
    byId("chat-compose").onkeydown = function (event) {
        event = event || window.event;
        var pathPanel = byId("chat-path-suggestions");
        var pathSuggestionsOpen = !!(pathMatches.length && pathPanel && pathPanel.style.display === "block");
        var mentionSuggestionsOpen = !!(mentionMatches.length && byId("chat-mention-suggestions").style.display === "block");
        var suggestionsOpen = pathSuggestionsOpen || mentionSuggestionsOpen;
        if (suggestionsOpen && (event.key === "ArrowDown" || event.keyCode === 40)) {
            if (event.preventDefault) event.preventDefault(); event.returnValue = false;
            if (pathSuggestionsOpen) setPathActive(pathActiveIndex + 1); else setMentionActive(mentionActiveIndex + 1);
            return false;
        }
        if (suggestionsOpen && (event.key === "ArrowUp" || event.keyCode === 38)) {
            if (event.preventDefault) event.preventDefault(); event.returnValue = false;
            if (pathSuggestionsOpen) setPathActive(pathActiveIndex - 1); else setMentionActive(mentionActiveIndex - 1);
            return false;
        }
        if (suggestionsOpen && ((event.key === "Enter" || event.keyCode === 13 || event.key === "Tab" || event.keyCode === 9) && !event.shiftKey)) {
            if (event.preventDefault) event.preventDefault(); event.returnValue = false;
            if (pathSuggestionsOpen) choosePathSuggestion(pathMatches[pathActiveIndex]); else chooseMention(mentionMatches[mentionActiveIndex]);
            return false;
        }
        if (suggestionsOpen && (event.key === "Escape" || event.keyCode === 27)) {
            if (event.preventDefault) event.preventDefault(); event.returnValue = false;
            if (pathSuggestionsOpen) hidePathSuggestions(true); else hideMentionSuggestions();
            return false;
        }
        if ((event.key === "Enter" || event.keyCode === 13) && !event.shiftKey) {
            if (event.preventDefault) event.preventDefault(); event.returnValue = false; sendMessage(); return false;
        }
    };
    byId("chat-emoji-toggle").onclick = function () {
        var opened = toggleChatUtilityPanel("chat-emoji-picker");
        if (!opened) { emojiActionMode = "compose"; reactionTargetId = null; return; }
        emojiActionMode = "compose"; reactionTargetId = null;
        byId("chat-emoji-mode-label").textContent = "Emoji";
        emojiCategory = recentReactionEmojis.length ? "Recent" : "All";
        updateEmojiGrid();
    };
    byId("chat-emoji-close").onclick = function () { closeChatUtilityPanel("chat-emoji-picker"); emojiActionMode = "compose"; reactionTargetId = null; };
    byId("chat-notifications-enable").onclick = function () {
        if (window.Notification && Notification.requestPermission) {
            Notification.requestPermission().then(function (permission) { status(permission === "granted" ? "Desktop notifications enabled." : "Desktop notifications were not enabled."); });
        } else { status("This browser does not support desktop notifications."); }
    };
    byId("chat-server-file-open").onclick = function () { openChatUtilityPanel("chat-server-picker"); loadServerFiles(); byId("chat-server-search").focus(); };
    byId("chat-server-file-close").onclick = function () { closeChatUtilityPanel("chat-server-picker"); };
    byId("chat-server-search").onkeyup = byId("chat-server-search").oninput = loadServerFiles;

    var chatSoundSearch = byId("chat-sound-search");
    var chatSoundResults = byId("chat-sound-results");
    var chatSoundSearchTimer = null;
    var chatSoundRequestNumber = 0;
    var chatSoundPreview = typeof window.Audio === "function" ? new Audio() : document.createElement("audio");
    var chatSoundPreviewButton = null;
    chatSoundPreview.preload = "none";
    chatSoundPreview.volume = 0.55;
    function stopChatSoundPreview() {
        chatSoundPreview.pause();
        try { chatSoundPreview.currentTime = 0; } catch (ignoreSoundTime) {}
        var previous = chatSoundResults.querySelectorAll(".chat-sound-preview");
        for (var i = 0; i < previous.length; i++) previous[i].textContent = "Preview";
        chatSoundPreviewButton = null;
    }
    function loadChatSounds() {
        stopChatSoundPreview();
        var requestNumber = ++chatSoundRequestNumber;
        var query = chatSoundSearch.value || "";
        chatSoundResults.innerHTML = "";
        chatSoundResults.appendChild(elem("p", "small", query ? "Searching sound effects..." : "Loading sound effects..."));
        xhr("GET", "/chat/sounds?q=" + encodeURIComponent(query), null, function (code, data) {
            if (requestNumber !== chatSoundRequestNumber) return;
            chatSoundResults.innerHTML = "";
            if (code !== 200 || !data || !data.ok) {
                chatSoundResults.appendChild(elem("p", "small", data && data.error ? data.error : "Unable to load sound effects."));
                return;
            }
            var sounds = data.sounds || [];
            if (!sounds.length) {
                chatSoundResults.appendChild(elem("p", "small", query ? "No matching sound effects." : "No sound effects found."));
                return;
            }
            for (var i = 0; i < sounds.length; i++) (function (sound) {
                var row = elem("div", "chat-sound-result");
                var details = elem("div", "chat-sound-result-info");
                details.appendChild(elem("strong", "chat-sound-result-name", sound.name || "Sound effect"));
                details.appendChild(elem("span", "small chat-sound-result-path", sound.path || ""));
                row.appendChild(details);
                var actions = elem("div", "chat-sound-result-actions");
                var preview = elem("button", "quiet-button", "Preview");
                preview.type = "button";
                preview.onclick = function () {
                    if (chatSoundPreview.getAttribute("data-current-path") === sound.path && !chatSoundPreview.paused) {
                        stopChatSoundPreview(); return;
                    }
                    stopChatSoundPreview();
                    chatSoundPreview.src = sound.url;
                    chatSoundPreview.setAttribute("data-current-path", sound.path || "");
                    chatSoundPreviewButton = preview;
                    preview.textContent = "Playing...";
                    var promise;
                    try { promise = chatSoundPreview.play(); } catch (ignoreSoundPreview) { promise = null; }
                    if (promise && promise.catch) promise.catch(function () {
                        if (chatSoundPreviewButton === preview) stopChatSoundPreview();
                        status("Sound preview was blocked by the browser.");
                    });
                };
                preview.className = "quiet-button chat-sound-preview";
                actions.appendChild(preview);
                var insert = elem("button", "quiet-button", "Insert");
                insert.type = "button";
                insert.onclick = function () {
                    var encodedPath = String(sound.path || "").split("/").map(function (part) { return encodeURIComponent(part); }).join("/");
                    var marker = "[[sound:" + encodedPath + "]]";
                    var area = byId("chat-compose");
                    var start = typeof area.selectionStart === "number" ? area.selectionStart : area.value.length;
                    var end = typeof area.selectionEnd === "number" ? area.selectionEnd : start;
                    var before = area.value.charAt(start - 1), after = area.value.charAt(end);
                    if (start > 0 && before && !/\s/.test(before)) marker = " " + marker;
                    if (after && !/\s/.test(after)) marker += " ";
                    insertText(marker);
                    closeChatUtilityPanel("chat-sound-picker");
                    stopChatSoundPreview();
                    status("Sound effect inserted. Send the message to share it.");
                };
                actions.appendChild(insert);
                row.appendChild(actions);
                chatSoundResults.appendChild(row);
            }(sounds[i]));
        });
    }
    byId("chat-sound-toggle").onclick = function () {
        var opened = toggleChatUtilityPanel("chat-sound-picker");
        if (opened) { loadChatSounds(); chatSoundSearch.focus(); }
        else { stopChatSoundPreview(); }
    };
    if (chatMemePanel && chatMemePanel.addEventListener) {
        chatMemePanel.addEventListener("click", function (event) {
            if (event && event.stopPropagation) event.stopPropagation();
        }, false);
    }
    var chatMemeToggle = byId("chat-meme-toggle");
    var chatMemeClose = byId("chat-meme-close");
    if (chatMemeToggle) chatMemeToggle.onclick = function () {
        toggleChatUtilityPanel("chat-meme-picker");
    };
    if (chatMemeClose) chatMemeClose.onclick = function () {
        closeChatUtilityPanel("chat-meme-picker");
    };
    byId("chat-sound-close").onclick = function () {
        closeChatUtilityPanel("chat-sound-picker"); stopChatSoundPreview();
    };
    chatSoundSearch.oninput = chatSoundSearch.onkeyup = function () {
        if (chatSoundSearchTimer) window.clearTimeout(chatSoundSearchTimer);
        chatSoundSearchTimer = window.setTimeout(loadChatSounds, 160);
    };
    chatSoundPreview.onended = function () {
        if (chatSoundPreviewButton) chatSoundPreviewButton.textContent = "Preview";
        chatSoundPreviewButton = null;
    };
    chatSoundPreview.onerror = function () {
        if (chatSoundPreviewButton) chatSoundPreviewButton.textContent = "Preview";
        chatSoundPreviewButton = null;
        status("Unable to preview this sound effect.");
    };

    var avatarUpload = byId("chat-avatar-input");
    avatarUpload.onchange = function () {
        if (!avatarUpload.files || !avatarUpload.files.length) return;
        var form = new FormData(); form.append("avatar_file", avatarUpload.files[0], avatarUpload.files[0].name); form.append("csrf", csrf);
        var request = new XMLHttpRequest(); request.open("POST", "/chat/avatar-upload", true); request.setRequestHeader("X-Filed-CSRF", csrf);
        request.onreadystatechange = function () {
            if (request.readyState !== 4) return;
            avatarUpload.value = "";
            var result = null; try { result = JSON.parse(request.responseText); } catch (ignore) {}
            if (request.status >= 200 && request.status < 300 && result && result.ok) { commandNotice("Avatar updated."); poll(true); }
            else commandNotice(result && result.error ? result.error : "Unable to upload avatar. Your role may not allow it.");
        };
        request.onerror = function () { avatarUpload.value = ""; commandNotice("Avatar upload connection failed."); };
        request.send(form);
    };
    var upload = byId("chat-file-input");
    /* Resolve the composer before registering clipboard or drag listeners. */
    var composeDrop = byId("chat-compose");
    function chatUploadFilename(file) {
        var name = file && file.name ? String(file.name) : "";
        if (name && name !== "undefined") return name;
        var mime = String(file && file.type || "").toLowerCase();
        var extension = mime === "image/jpeg" ? ".jpg" :
            mime === "image/png" ? ".png" :
            mime === "image/gif" ? ".gif" :
            mime === "image/webp" ? ".webp" :
            mime === "image/bmp" || mime === "image/x-ms-bmp" ? ".bmp" :
            mime === "image/avif" ? ".avif" :
            mime === "image/tiff" ? ".tif" :
            mime === "image/heic" ? ".heic" :
            mime === "image/heif" ? ".heif" :
            mime === "image/x-icon" || mime === "image/vnd.microsoft.icon" ? ".ico" :
            mime === "image/svg+xml" ? ".svg" :
            mime === "audio/mpeg" ? ".mp3" :
            mime === "audio/ogg" ? ".ogg" :
            mime === "audio/wav" ? ".wav" :
            mime === "video/mp4" ? ".mp4" :
            mime === "application/pdf" ? ".pdf" : ".bin";
        return "pasted-file" + extension;
    }
    function uploadChatFile(file) { return uploadChatFileWithDone(file, null); }
    function uploadChatFileWithDone(file, done) {
        if (!file) { if (done) done(); return; }
        var filename = chatUploadFilename(file);
        var data = new FormData(); data.append("chat_file", file, filename); data.append("csrf", csrf); data.append("path", chatPath);
        byId("chat-upload-progress").style.display = "block"; byId("chat-upload-bar").style.width = "0%";
        byId("chat-send").disabled = true;
        var request = new XMLHttpRequest(); request.open("POST", "/chat/upload", true); request.setRequestHeader("X-Filed-CSRF", csrf);
        request.upload.onprogress = function (event) {
            byId("chat-upload-progress").style.display = "block";
            if (event.lengthComputable) { var percent = Math.round(event.loaded / event.total * 100); byId("chat-upload-bar").style.width = percent + "%"; status("Uploading file... " + percent + "%"); }
            else status("Uploading file...");
        };
        request.onreadystatechange = function () {
            if (request.readyState !== 4) return;
            upload.value = ""; byId("chat-upload-progress").style.display = "none"; byId("chat-send").disabled = false;
            var result = null; try { result = JSON.parse(request.responseText); } catch (ignore) {}
            if (request.status >= 200 && request.status < 300 && result && result.ok) {
                setPendingFile(result.file || {id: result.id, name: result.name, mime: "application/octet-stream", size: result.size});
                status("Upload ready: " + (result.file ? result.file.name : result.name));
                if (done) done(true, "");
            } else {
                var uploadError = result && result.error ? result.error : "Upload failed.";
                status(uploadError);
                if (done) done(false, uploadError);
            }
        };
        request.onerror = function () {
            byId("chat-upload-progress").style.display = "none"; byId("chat-send").disabled = false;
            status("Upload connection failed."); if (done) done(false, "Upload connection failed.");
        };
        request.send(data);
    }
    document.addEventListener("filed:meme-done", function (event) {
        var detail = event && event.detail ? event.detail : {};
        if (!detail.file) { if (detail.complete) detail.complete(false, "Meme image is missing."); return; }
        uploadChatFileWithDone(detail.file, function (ok, message) {
            if (ok) {
                closeChatUtilityPanel("chat-meme-picker");
                var composer = byId("chat-compose");
                if (composer) composer.focus();
                status("Meme attached to your message. Press Send to share it.");
                if (detail.complete) detail.complete(true, "");
            } else if (detail.complete) detail.complete(false, message || "Unable to attach meme.");
        });
    }, false);
    function uploadChatFiles(files) {
        var index = 0;
        function next() { if (index >= files.length) { upload.value = ""; status(files.length + " attachment(s) ready."); return; } uploadChatFileWithDone(files[index++], next); }
        next();
    }
    upload.onchange = function () {
        if (upload.files && upload.files.length) uploadChatFiles(Array.prototype.slice.call(upload.files));
    };
    function clipboardChatFiles(clipboard) {
        var files = [], keys = {}, i, file, items, item, kind, type, key;
        if (!clipboard) return files;
        function addFile(candidate) {
            if (!candidate || typeof candidate !== "object") return;
            /* Clipboard File objects may be recreated by getAsFile(), so
               object identity alone is not enough to detect duplicates. lastModified
               is not part of the key: files and items describe the same pasted
               screenshot but report different times. */
            key = [candidate.name || "", candidate.type || "", candidate.size || 0].join("|");
            if (keys[key]) return;
            keys[key] = true;
            files.push(candidate);
        }
        if (clipboard.files) {
            for (i = 0; i < clipboard.files.length; i++) addFile(clipboard.files[i]);
        }
        /* Always inspect items too. Several browsers expose copied screenshots
           only as an image/* DataTransferItem, not through clipboard.files. */
        items = files.length ? [] : (clipboard.items || []);
        for (i = 0; i < items.length; i++) {
            item = items[i];
            if (!item || typeof item.getAsFile !== "function") continue;
            kind = String(item.kind || "").toLowerCase();
            type = String(item.type || "").toLowerCase();
            if (kind !== "file" && type.indexOf("image/") !== 0) continue;
            try { file = item.getAsFile(); } catch (ignoreClipboardItem) { file = null; }
            addFile(file);
        }
        /* Some apps put copied images into an HTML data URL instead of a
           FileList/DataTransferItem. Accept only local base64 image data. */
        if (!files.length && clipboard.getData && typeof window.Blob === "function" &&
                typeof window.atob === "function" && typeof window.Uint8Array === "function") {
            var html = "", match = null;
            try { html = clipboard.getData("text/html") || ""; } catch (ignoreClipboardHTML) {}
            match = html.match(/<img\b[^>]*?src\s*=\s*["'](data:image\/(?:png|jpeg|jpg|gif|webp|bmp|avif|tiff|heic|heif);base64,[a-z0-9+/=\s]+)["']/i);
            if (match) {
                try {
                    var dataUrl = match[1].replace(/\s/g, "");
                    var comma = dataUrl.indexOf(","), mimeMatch = /^data:(image\/[a-z0-9.+-]+);base64,/i.exec(dataUrl);
                    if (comma > 0 && mimeMatch && dataUrl.length < 32 * 1024 * 1024) {
                        var binary = window.atob(dataUrl.slice(comma + 1)), bytes = new window.Uint8Array(binary.length);
                        for (i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
                        addFile(new window.Blob([bytes], {type: mimeMatch[1].toLowerCase()}));
                    }
                } catch (ignoreEmbeddedImage) {}
            }
        }
        return files;
    }
    if (composeDrop) composeDrop.addEventListener("paste", function (event) {
        event = event || window.event;
        var clipboard = event && (event.clipboardData || window.clipboardData);
        var files = clipboardChatFiles(clipboard);
        /* Leave ordinary text/HTML paste untouched. Only intercept a paste that
           actually contains File objects, such as copied screenshots or files. */
        if (!files.length) return;
        if (event.preventDefault) event.preventDefault();
        event.returnValue = false;
        if (event.stopPropagation) event.stopPropagation();
        uploadChatFiles(files);
    }, false);
    function attachFiledPathToChat(path) {
        if (!path || path.charAt(0) === "/" || path.indexOf("..") >= 0) return;
        xhr("POST", "/chat/attach-server-file", encode({csrf: csrf, path: path}), function (code, data) {
            if (code >= 200 && code < 300 && data && data.ok) {
                setPendingFile(data.file);
                status("Filed file attached: " + (data.file && data.file.name ? data.file.name : path));
            } else status(data && data.error ? data.error : "That Filed file cannot be attached to this chat.");
        });
    }
    var composeDropZone = composeDrop && composeDrop.parentNode;
    function dataTransferHasType(transfer, wanted) {
        if (!transfer || !transfer.types) return false;
        var types = transfer.types, i;
        wanted = String(wanted || "").toLowerCase();
        try { if (typeof types.contains === "function" && types.contains(wanted)) return true; } catch (ignoreContains) {}
        try { if (typeof types.indexOf === "function" && types.indexOf(wanted) >= 0) return true; } catch (ignoreIndexOf) {}
        for (i = 0; i < types.length; i++) if (String(types[i]).toLowerCase() === wanted) return true;
        return false;
    }
    function chatDropHasFiles(transfer) {
        if (!transfer) return false;
        if (transfer.files && transfer.files.length) return true;
        if (dataTransferHasType(transfer, "Files")) return true;
        /* During dragover some browsers expose only DataTransfer.items. */
        var items = transfer.items || [], i, item;
        for (i = 0; i < items.length; i++) {
            item = items[i];
            if (item && String(item.kind || "").toLowerCase() === "file") return true;
        }
        return false;
    }
    function chatDroppedFiles(transfer) {
        var files = [], seen = {}, i, item, file, key;
        function add(candidate) {
            if (!candidate) return;
            key = [candidate.name || "", candidate.type || "", candidate.size || 0,
                candidate.lastModified || 0].join("|");
            if (seen[key]) return;
            seen[key] = true;
            files.push(candidate);
        }
        if (!transfer) return files;
        if (transfer.files) for (i = 0; i < transfer.files.length; i++) add(transfer.files[i]);
        /* Firefox and some WebKit builds expose dropped files through items
           even when the FileList is empty. */
        if (!files.length && transfer.items) {
            for (i = 0; i < transfer.items.length; i++) {
                item = transfer.items[i];
                if (!item || String(item.kind || "").toLowerCase() !== "file" || typeof item.getAsFile !== "function") continue;
                try { file = item.getAsFile(); } catch (ignoreDroppedItem) { file = null; }
                add(file);
            }
        }
        return files;
    }
    function clearChatDropHighlight() {
        if (!composeDropZone) return;
        composeDropZone.className = String(composeDropZone.className).replace(/\s*chat-drag-over/g, "");
    }
    function handleChatDragOver(event) {
        var transfer = event.dataTransfer;
        var filedPath = dataTransferHasType(transfer, "application/x-filed-path");
        if (!chatDropHasFiles(transfer) && !filedPath) return;
        if (event.preventDefault) event.preventDefault();
        event.returnValue = false;
        if (event.stopPropagation) event.stopPropagation();
        if (transfer) transfer.dropEffect = "copy";
        if (composeDropZone && String(composeDropZone.className).indexOf("chat-drag-over") < 0) {
            composeDropZone.className += " chat-drag-over";
        }
    }
    if (composeDropZone) {
        /* Listen on the whole composer, not only the textarea. This supports
           drops over the attachment/status rows and keeps the document-level
           folder uploader from consuming chat attachments. */
        composeDropZone.addEventListener("dragenter", handleChatDragOver, false);
        composeDropZone.addEventListener("dragover", handleChatDragOver, false);
        composeDropZone.addEventListener("dragleave", function (event) {
            var related = event.relatedTarget;
            if (!related || !(composeDropZone.contains ? composeDropZone.contains(related) : false)) clearChatDropHighlight();
        }, false);
        composeDropZone.addEventListener("drop", function (event) {
            var transfer = event.dataTransfer;
            var filedPath = "", files = [];
            try { filedPath = transfer ? transfer.getData("application/x-filed-path") : ""; } catch (ignoreFiledPath) {}
            if (filedPath || chatDropHasFiles(transfer)) {
                if (event.preventDefault) event.preventDefault();
                event.returnValue = false;
                if (event.stopPropagation) event.stopPropagation();
                if (filedPath) {
                    attachFiledPathToChat(filedPath);
                } else {
                    files = chatDroppedFiles(transfer);
                    if (files.length) uploadChatFiles(files);
                    else status("The browser did not expose the dropped file. Try dropping it again or use Attach.");
                }
            }
            clearChatDropHighlight();
        }, false);
    }
    var emojiForm = byId("chat-emoji-form");
    function resetEmojiEditMode() {
        byId("chat-emoji-edit-id").value = "";
        byId("chat-emoji-shortcode").readOnly = false;
        byId("chat-emoji-shortcode").value = "";
        byId("chat-emoji-submit").value = "Add emoji";
        byId("chat-emoji-cancel-edit").style.display = "none";
    }
    function beginEmojiImageEdit(item) {
        if (!item || !item.id || !item.code || !item.can_edit) return;
        byId("chat-emoji-edit-id").value = item.id;
        byId("chat-emoji-shortcode").value = item.code;
        byId("chat-emoji-shortcode").readOnly = true;
        byId("chat-emoji-submit").value = "Replace image";
        byId("chat-emoji-cancel-edit").style.display = "inline-block";
        status("Choose a replacement image for :" + item.code + ":");
        byId("chat-emoji-file").click();
    }
    emojiForm.onsubmit = function (event) {
        event = event || window.event; if (event.preventDefault) event.preventDefault(); event.returnValue = false;
        var isEditing = !!byId("chat-emoji-edit-id").value;
        var data = new FormData(emojiForm), request = new XMLHttpRequest(); request.open("POST", "/chat/emoji-upload", true); request.setRequestHeader("X-Filed-CSRF", csrf);
        request.onreadystatechange = function () {
            if (request.readyState !== 4) return;
            var result = null; try { result = JSON.parse(request.responseText); } catch (ignore) {}
            if (request.status >= 200 && request.status < 300 && result && result.ok) {
                emojiForm.reset(); resetEmojiEditMode();
                status(isEditing ? "Custom emoji image updated." : "Custom emoji added.");
                poll(true);
            } else status(result && result.error ? result.error : (isEditing ? "Unable to update custom emoji image." : "Unable to add custom emoji."));
        };
        request.send(data); return false;
    };
    byId("chat-emoji-cancel-edit").onclick = function () {
        emojiForm.reset(); resetEmojiEditMode(); status("Emoji image edit cancelled.");
    };
    byId("chat-emoji-file").onchange = function () {
        if (this.files && this.files.length) emojiForm.onsubmit({preventDefault: function () {}, returnValue: true});
    };
    poll(true);
    chatPollTimer = window.setInterval(function () {
        if (!isCurrentChatInstance()) { stopChatInstance(); return; }
        poll(false);
    }, 2500);
}());

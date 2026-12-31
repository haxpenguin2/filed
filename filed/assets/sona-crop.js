/* Filed 1.2.182: About Me sona picker. Choose a picture, drag/zoom/rotate/flip it inside a square, save a 512x512 PNG. */
(function () {
    "use strict";
    var form = document.getElementById("account-sona-form");
    var input = document.getElementById("account-sona-file");
    var panel = document.getElementById("account-sona-crop");
    var canvas = document.getElementById("account-sona-canvas");
    if (!form || !input || !panel || !canvas || !canvas.getContext) { return; }
    var zoomInput = document.getElementById("account-sona-zoom");
    var rotateInput = document.getElementById("account-sona-rotate");
    var originalBox = document.getElementById("account-sona-original");
    var statusNode = document.getElementById("account-sona-status");
    var hintNode = document.getElementById("account-sona-hint");
    var VIEW = canvas.width;      // on-screen crop square
    var OUT = 512;                // saved image size
    var ctx = canvas.getContext("2d");
    var image = null, isGif = false;
    var state = { zoom: 1, rot: 0, flip: 1, x: 0, y: 0 };
    var drag = null;

    function say(text) { if (statusNode) { statusNode.textContent = text; } }

    function baseScale(size) {
        // "Cover" fit: the shorter side of the picture fills the square at zoom 1.
        return size / Math.min(image.naturalWidth || image.width, image.naturalHeight || image.height);
    }

    function paint(target, size) {
        var c = target.getContext("2d"), k = size / VIEW, s;
        c.clearRect(0, 0, size, size);
        if (!image) { return; }
        s = baseScale(size) * state.zoom;
        c.save();
        c.translate(size / 2 + state.x * k, size / 2 + state.y * k);
        c.rotate(state.rot * Math.PI / 180);
        c.scale(s * state.flip, s);
        c.drawImage(image, -(image.naturalWidth || image.width) / 2, -(image.naturalHeight || image.height) / 2);
        c.restore();
    }

    function render() { paint(canvas, VIEW); }

    function clampOffsets() {
        var limit = VIEW * state.zoom;
        state.x = Math.max(-limit, Math.min(limit, state.x));
        state.y = Math.max(-limit, Math.min(limit, state.y));
    }

    function syncControls() {
        if (zoomInput) { zoomInput.value = String(Math.round(state.zoom * 100)); }
        if (rotateInput) { rotateInput.value = String(Math.round(state.rot)); }
    }

    function reset() {
        state.zoom = 1; state.rot = 0; state.flip = 1; state.x = 0; state.y = 0;
        syncControls(); render();
    }

    function loadFile(file) {
        var reader;
        image = null;
        if (!file || !/^image\/(png|jpeg|gif|webp)$/i.test(file.type || "") || !window.FileReader) {
            panel.style.display = "none";
            return;
        }
        if (file.size > 8 * 1024 * 1024) {
            panel.style.display = "none";
            say("That image is larger than 8 MB.");
            return;
        }
        isGif = /gif/i.test(file.type);
        reader = new FileReader();
        reader.onerror = function () { panel.style.display = "none"; say("That file could not be read."); };
        reader.onload = function () {
            // A data: URL is used because Filed's Content-Security-Policy does not allow blob: images.
            var img = new Image();
            img.onload = function () {
                image = img;
                panel.style.display = "block";
                if (originalBox) { originalBox.checked = false; }
                if (hintNode) {
                    hintNode.textContent = isGif
                        ? "Cropping a GIF saves a still picture. Tick \u201cskip cropping\u201d to keep the animation."
                        : "Drag the picture to position it. The square is what people see.";
                }
                say("Ready to save.");
                reset();
            };
            img.onerror = function () { panel.style.display = "none"; say("That file could not be read as an image."); };
            img.src = String(reader.result);
        };
        reader.readAsDataURL(file);
    }

    function pointerPos(event) {
        var rect = canvas.getBoundingClientRect(), t = event.touches && event.touches[0] ? event.touches[0] : event;
        var sx = rect.width ? VIEW / rect.width : 1;
        return { x: (t.clientX - rect.left) * sx, y: (t.clientY - rect.top) * sx };
    }
    function down(event) {
        if (!image) { return; }
        var p = pointerPos(event);
        drag = { px: p.x, py: p.y, sx: state.x, sy: state.y };
        if (event.preventDefault) { event.preventDefault(); }
    }
    function move(event) {
        if (!drag) { return; }
        var p = pointerPos(event);
        state.x = drag.sx + (p.x - drag.px);
        state.y = drag.sy + (p.y - drag.py);
        clampOffsets(); render();
        if (event.preventDefault) { event.preventDefault(); }
    }
    function up() { drag = null; }

    canvas.addEventListener("mousedown", down, false);
    window.addEventListener("mousemove", move, false);
    window.addEventListener("mouseup", up, false);
    canvas.addEventListener("touchstart", down, false);
    canvas.addEventListener("touchmove", move, false);
    canvas.addEventListener("touchend", up, false);
    canvas.addEventListener("wheel", function (event) {
        if (!image) { return; }
        state.zoom = Math.max(1, Math.min(4, state.zoom * (event.deltaY < 0 ? 1.06 : 1 / 1.06)));
        syncControls(); clampOffsets(); render();
        event.preventDefault();
    }, false);

    function bindClick(id, handler) {
        var node = document.getElementById(id);
        if (!node) { return; }
        node.addEventListener("click", function (event) { event.preventDefault(); if (image) { handler(); } }, false);
    }
    if (zoomInput) {
        zoomInput.addEventListener("input", function () {
            state.zoom = Math.max(1, Math.min(4, (parseInt(zoomInput.value, 10) || 100) / 100));
            clampOffsets(); render();
        }, false);
    }
    if (rotateInput) {
        rotateInput.addEventListener("input", function () {
            state.rot = parseInt(rotateInput.value, 10) || 0;
            render();
        }, false);
    }
    bindClick("account-sona-reset", reset);
    bindClick("account-sona-rot90", function () {
        state.rot = ((Math.round(state.rot / 90) * 90 + 90 + 180) % 360) - 180;
        syncControls(); render();
    });
    bindClick("account-sona-flip", function () { state.flip = -state.flip; render(); });

    input.addEventListener("change", function () { loadFile(input.files && input.files[0]); }, false);

    function dataUrlToBlob(url) {
        var parts = url.split(","), bin = atob(parts[1]), bytes = new Uint8Array(bin.length), i;
        for (i = 0; i < bin.length; i++) { bytes[i] = bin.charCodeAt(i); }
        return new Blob([bytes], { type: "image/png" });
    }

    function croppedBlob(callback) {
        var out = document.createElement("canvas");
        out.width = OUT; out.height = OUT;
        paint(out, OUT);
        if (out.toBlob) { out.toBlob(function (blob) { callback(blob); }, "image/png"); return; }
        try { callback(dataUrlToBlob(out.toDataURL("image/png"))); } catch (error) { callback(null); }
    }

    form.addEventListener("submit", function (event) {
        var fields, request, button;
        if (!image || !panel || panel.style.display === "none" || (originalBox && originalBox.checked)) { return; }  // normal upload
        if (!window.FormData || !window.XMLHttpRequest) { return; }
        event.preventDefault();
        button = document.getElementById("account-sona-save");
        if (button) { button.disabled = true; }
        say("Saving...");
        croppedBlob(function (blob) {
            if (!blob) { say("Cropping is not supported here. Tick \u201cskip cropping\u201d to upload the original."); if (button) { button.disabled = false; } return; }
            fields = new FormData();
            fields.append("csrf", form.elements.csrf.value);
            fields.append("action", "upload");
            fields.append("sona_file", blob, "sona.png");
            request = new XMLHttpRequest();
            request.open("POST", form.getAttribute("action"), true);
            request.setRequestHeader("X-Requested-With", "filed-sona");
            request.onreadystatechange = function () {
                var data = null;
                if (request.readyState !== 4) { return; }
                try { data = JSON.parse(request.responseText); } catch (error) { data = null; }
                if (request.status >= 200 && request.status < 300 && data && data.ok) {
                    window.location.href = "/account?sona=saved#sona";
                } else {
                    say((data && data.error) || "Could not save your sona.");
                    if (button) { button.disabled = false; }
                }
            };
            request.send(fields);
        });
    }, false);
}());

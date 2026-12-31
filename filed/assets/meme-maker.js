(function () {
    "use strict";
    var root = document.getElementById("meme-maker");
    if (!root) return;
    function byId(id) { return document.getElementById(id); }
    var canvas = byId("meme-canvas"), ctx = canvas.getContext("2d"), image = null, objectUrl = "";
    var imageInput = byId("meme-image"), statusNode = byId("meme-status"), emptyNode = byId("meme-empty");
    var drawQueued = false;
    // Caption positions. Each caption keeps a drag offset, stored as a fraction of the
    // canvas size so it survives switching to an image with different dimensions.
    // captionBoxes is rebuilt on every render and is what pointer hit-testing uses.
    var offsets = { top: { x: 0, y: 0 }, bottom: { x: 0, y: 0 } };
    var captionBoxes = [], hoverOffset = null, drag = null;
    // Animated GIF state. `anim` is null for still images. For a GIF, `image` is a
    // small stand-in object carrying the natural size so the existing gates still work.
    var anim = null, animTimer = 0, loadToken = 0, encoding = false;
    var frameCanvas = document.createElement("canvas"), frameCtx = frameCanvas.getContext("2d");
    var overlay = document.createElement("canvas"), overlayCtx = overlay.getContext("2d");
    var MAX_GIF_EDGE = 720, MAX_GIF_FRAMES = 600, MAX_GIF_BYTES = 320 * 1024 * 1024;

    function status(value, isError) {
        statusNode.textContent = value;
        statusNode.className = "meme-maker-status" + (isError ? " is-error" : "");
    }

    /* ---------- GIF decoding ---------- */
    function lzwDecode(minCode, data, pixelCount) {
        var clear = 1 << minCode, eoi = clear + 1, size = minCode + 1, next = eoi + 1;
        var prefix = new Uint16Array(4096), suffix = new Uint8Array(4096), stack = new Uint8Array(4097);
        var out = new Uint8Array(pixelCount);
        var bits = 0, datum = 0, first = 0, old = -1, top = 0, pi = 0, di = 0, code, inCode;
        for (code = 0; code < clear; code++) { prefix[code] = 0; suffix[code] = code; }
        while (pi < pixelCount) {
            if (top === 0) {
                if (bits < size) {
                    if (di >= data.length) break;
                    datum |= data[di++] << bits; bits += 8; continue;
                }
                code = datum & ((1 << size) - 1); datum >>= size; bits -= size;
                if (code > next || code === eoi) break;
                if (code === clear) { size = minCode + 1; next = eoi + 1; old = -1; continue; }
                if (old === -1) { stack[top++] = suffix[code]; old = code; first = code; continue; }
                inCode = code;
                if (code === next) { stack[top++] = first; code = old; }
                while (code >= clear) { stack[top++] = suffix[code]; code = prefix[code]; }
                first = suffix[code] & 255; stack[top++] = first;
                if (next < 4096) {
                    prefix[next] = old; suffix[next] = first; next++;
                    if ((next & ((1 << size) - 1)) === 0 && next < 4096) size++;
                }
                old = inCode;
            }
            top--; out[pi++] = stack[top];
        }
        return out;
    }
    function decodeGif(buffer) {
        var d = new Uint8Array(buffer), p = 6, w, h, flags, gct = null, size, n, i;
        if (d.length < 14 || d[0] !== 71 || d[1] !== 73 || d[2] !== 70) throw new Error("Not a GIF");
        w = d[6] | (d[7] << 8); h = d[8] | (d[9] << 8); flags = d[10]; p = 13;
        if (!w || !h) throw new Error("Empty GIF");
        if (flags & 128) { size = 3 * (1 << ((flags & 7) + 1)); gct = d.subarray(p, p + size); p += size; }
        var frames = [], gce = null, comp = new Uint8ClampedArray(w * h * 4), saved = null;
        var prevDisposal = 0, prevRect = null, totalBytes = 0;
        while (p < d.length) {
            var b = d[p++];
            if (b === 33) {
                var label = d[p++];
                if (label === 249) {
                    var pf = d[p + 1];
                    gce = { disposal: (pf >> 2) & 7, transparent: (pf & 1) ? d[p + 4] : -1, delay: (d[p + 2] | (d[p + 3] << 8)) };
                    p += 5;
                    while ((n = d[p++])) p += n;
                } else { while ((n = d[p++])) p += n; }
            } else if (b === 44) {
                var ix = d[p] | (d[p + 1] << 8), iy = d[p + 2] | (d[p + 3] << 8);
                var iw = d[p + 4] | (d[p + 5] << 8), ih = d[p + 6] | (d[p + 7] << 8), f = d[p + 8];
                p += 9;
                var ct = gct;
                if (f & 128) { size = 3 * (1 << ((f & 7) + 1)); ct = d.subarray(p, p + size); p += size; }
                var minCode = d[p++], chunks = [], len = 0;
                while ((n = d[p++])) { chunks.push(d.subarray(p, p + n)); len += n; p += n; }
                var data = new Uint8Array(len), at = 0;
                for (i = 0; i < chunks.length; i++) { data.set(chunks[i], at); at += chunks[i].length; }
                var idx = lzwDecode(minCode, data, iw * ih);
                if (f & 64) {
                    var fixed = new Uint8Array(iw * ih), starts = [0, 4, 2, 1], steps = [8, 8, 4, 2], row = 0, pass, y;
                    for (pass = 0; pass < 4; pass++) for (y = starts[pass]; y < ih; y += steps[pass]) {
                        fixed.set(idx.subarray(row * iw, row * iw + iw), y * iw); row++;
                    }
                    idx = fixed;
                }
                // Apply the previous frame's disposal before drawing this one.
                if (prevDisposal === 3 && saved) comp.set(saved);
                else if (prevDisposal === 2 && prevRect) {
                    var cy, cx;
                    for (cy = prevRect.y; cy < prevRect.y + prevRect.h && cy < h; cy++)
                        for (cx = prevRect.x; cx < prevRect.x + prevRect.w && cx < w; cx++) {
                            var o = (cy * w + cx) * 4; comp[o] = comp[o + 1] = comp[o + 2] = comp[o + 3] = 0;
                        }
                }
                var disposal = gce ? gce.disposal : 0, trans = gce ? gce.transparent : -1;
                if (disposal === 3) saved = new Uint8ClampedArray(comp);
                if (ct) {
                    var yy, xx, v, dst;
                    for (yy = 0; yy < ih; yy++) {
                        if (iy + yy >= h) break;
                        for (xx = 0; xx < iw; xx++) {
                            if (ix + xx >= w) break;
                            v = idx[yy * iw + xx];
                            if (v === trans) continue;
                            dst = ((iy + yy) * w + ix + xx) * 4;
                            comp[dst] = ct[v * 3]; comp[dst + 1] = ct[v * 3 + 1]; comp[dst + 2] = ct[v * 3 + 2]; comp[dst + 3] = 255;
                        }
                    }
                }
                totalBytes += comp.length;
                if (frames.length >= MAX_GIF_FRAMES) throw new Error("That GIF has too many frames (limit " + MAX_GIF_FRAMES + ").");
                if (totalBytes > MAX_GIF_BYTES) throw new Error("That GIF is too large to edit in the browser.");
                var delay = gce ? gce.delay * 10 : 100;
                frames.push({ data: new Uint8ClampedArray(comp), delay: delay < 20 ? 100 : delay });
                prevDisposal = disposal; prevRect = { x: ix, y: iy, w: iw, h: ih }; gce = null;
            } else if (b === 59) break;
            else if (b === 0) continue;
            else break;
        }
        if (!frames.length) throw new Error("No frames in GIF");
        return { width: w, height: h, frames: frames };
    }

    /* ---------- GIF encoding ---------- */
    function median5(counts) {
        // Median-cut over a 5-bit-per-channel histogram. Returns a 255 colour palette.
        var bins = [], i;
        for (i = 0; i < 32768; i++) if (counts[i]) bins.push(i);
        function chan(bin, c) { return c === 0 ? (bin >> 10) & 31 : c === 1 ? (bin >> 5) & 31 : bin & 31; }
        var boxes = [{ bins: bins }], target = 255;
        function range(box) {
            var mn = [31, 31, 31], mx = [0, 0, 0], k, c, v;
            for (k = 0; k < box.bins.length; k++) for (c = 0; c < 3; c++) {
                v = chan(box.bins[k], c); if (v < mn[c]) mn[c] = v; if (v > mx[c]) mx[c] = v;
            }
            var best = 0, span = mx[0] - mn[0];
            if (mx[1] - mn[1] > span) { best = 1; span = mx[1] - mn[1]; }
            if (mx[2] - mn[2] > span) { best = 2; span = mx[2] - mn[2]; }
            return { channel: best, span: span };
        }
        while (boxes.length < target) {
            var pick = -1, pickScore = 0, bi, r, score;
            for (bi = 0; bi < boxes.length; bi++) {
                if (boxes[bi].bins.length < 2) continue;
                r = range(boxes[bi]); boxes[bi].r = r;
                score = r.span * Math.sqrt(boxes[bi].bins.length);
                if (score > pickScore) { pickScore = score; pick = bi; }
            }
            if (pick < 0) break;
            var box = boxes[pick], ch = box.r.channel, total = 0, k2, acc = 0, cut;
            box.bins.sort(function (a, b) { return chan(a, ch) - chan(b, ch); });
            for (k2 = 0; k2 < box.bins.length; k2++) total += counts[box.bins[k2]];
            for (cut = 0; cut < box.bins.length - 2; cut++) { acc += counts[box.bins[cut]]; if (acc * 2 >= total) break; }
            boxes.splice(pick, 1, { bins: box.bins.slice(0, cut + 1) }, { bins: box.bins.slice(cut + 1) });
        }
        var palette = new Uint8Array(256 * 3), count = 0;
        boxes.forEach(function (bx) {
            var rs = 0, gs = 0, bs = 0, tw = 0, k, bin, wgt;
            for (k = 0; k < bx.bins.length; k++) {
                bin = bx.bins[k]; wgt = counts[bin]; tw += wgt;
                rs += wgt * chan(bin, 0); gs += wgt * chan(bin, 1); bs += wgt * chan(bin, 2);
            }
            if (!tw) return;
            palette[count * 3] = Math.round(rs / tw * 255 / 31);
            palette[count * 3 + 1] = Math.round(gs / tw * 255 / 31);
            palette[count * 3 + 2] = Math.round(bs / tw * 255 / 31);
            count++;
        });
        return { palette: palette, count: count };
    }
    function buildLookup(pal) {
        var lut = new Uint8Array(32768), bin, r, g, b, i, best, bd, dr, dg, db, dist;
        for (bin = 0; bin < 32768; bin++) {
            r = ((bin >> 10) & 31) * 255 / 31; g = ((bin >> 5) & 31) * 255 / 31; b = (bin & 31) * 255 / 31;
            best = 0; bd = 1e12;
            for (i = 0; i < pal.count; i++) {
                dr = r - pal.palette[i * 3]; dg = g - pal.palette[i * 3 + 1]; db = b - pal.palette[i * 3 + 2];
                dist = dr * dr * 3 + dg * dg * 4 + db * db * 2;
                if (dist < bd) { bd = dist; best = i; }
            }
            lut[bin] = best;
        }
        return lut;
    }
    var lzwDict = new Int32Array(4096 * 256);
    function resetDict(dict) {
        if (dict.fill) dict.fill(-1);
        else for (var z = 0; z < dict.length; z++) dict[z] = -1;
    }
    function lzwEncode(pixels, out) {
        // Variable code size LZW, 8-bit minimum code size, written as GIF sub-blocks into `out`.
        var initBits = 9, nBits = 9, maxCode = (1 << nBits) - 1, clearCode = 256, eofCode = 257, freeEnt = 258;
        var dict = lzwDict, accum = 0, curBits = 0, bytes = [], clearFlag = false, i, c, ent, key;
        resetDict(dict);
        function output(code) {
            accum |= code << curBits; curBits += nBits;
            while (curBits >= 8) { bytes.push(accum & 255); accum >>= 8; curBits -= 8; }
            if (freeEnt > maxCode || clearFlag) {
                if (clearFlag) { nBits = initBits; maxCode = (1 << nBits) - 1; clearFlag = false; }
                else { nBits++; maxCode = nBits === 12 ? 4096 : (1 << nBits) - 1; }
            }
            if (code === eofCode) { while (curBits > 0) { bytes.push(accum & 255); accum >>= 8; curBits -= 8; } }
        }
        output(clearCode);
        ent = pixels[0];
        for (i = 1; i < pixels.length; i++) {
            c = pixels[i]; key = ent * 256 + c;
            if (dict[key] >= 0) { ent = dict[key]; continue; }
            output(ent); ent = c;
            if (freeEnt < 4096) { dict[key] = freeEnt++; }
            else {
                resetDict(dict);
                freeEnt = 258; clearFlag = true; output(clearCode);
            }
        }
        output(ent); output(eofCode);
        out.push(8);
        for (i = 0; i < bytes.length; i += 255) {
            var chunk = Math.min(255, bytes.length - i);
            out.push(chunk);
            for (var j = 0; j < chunk; j++) out.push(bytes[i + j]);
        }
        out.push(0);
    }
    function u16(out, v) { out.push(v & 255, (v >> 8) & 255); }
    function encodeGifBlob(done) {
        if (encoding) return;
        encoding = true;
        var W = canvas.width, H = canvas.height, n = anim.frames.length, savedCur = anim.cur;
        if (animTimer) { clearTimeout(animTimer); animTimer = 0; }
        rebuildOverlay();
        var counts = new Int32Array(32768), anyTransparent = false, fi = 0;
        function grab(i) { anim.cur = i; paint(true); return ctx.getImageData(0, 0, W, H).data; }
        function finish(ok, blobOrMessage) {
            encoding = false; anim.cur = savedCur; render(); startAnim();
            if (ok) done(blobOrMessage); else status(blobOrMessage, true);
        }
        function pass1() {
            if (fi >= n) { fi = 0; return setTimeout(pass2Start, 0); }
            var data = grab(fi), p;
            for (p = 0; p < data.length; p += 4) {
                if (data[p + 3] < 128) { anyTransparent = true; continue; }
                if ((p >> 2) % 3 === 0) counts[((data[p] >> 3) << 10) | ((data[p + 1] >> 3) << 5) | (data[p + 2] >> 3)]++;
            }
            status("Preparing GIF… " + (fi + 1) + "/" + n);
            fi++; setTimeout(pass1, 0);
        }
        var out = [], lut, prevIdx = null;
        function pass2Start() {
            var pal;
            try { pal = median5(counts); lut = buildLookup(pal); } catch (e) { return finish(false, "Unable to build the GIF palette."); }
            out.push(71, 73, 70, 56, 57, 97); u16(out, W); u16(out, H);
            out.push(247, 0, 0);
            var i; for (i = 0; i < 768; i++) out.push(pal.palette[i]);
            out.push(33, 255, 11, 78, 69, 84, 83, 67, 65, 80, 69, 50, 46, 48, 3, 1, 0, 0, 0);
            fi = 0; setTimeout(pass2, 0);
        }
        function pass2() {
            if (fi >= n) {
                out.push(59);
                return finish(true, new Blob([new Uint8Array(out)], { type: "image/gif" }));
            }
            var data = grab(fi), idx = new Uint8Array(W * H), p, q, bin;
            for (p = 0, q = 0; p < data.length; p += 4, q++) {
                if (data[p + 3] < 128) idx[q] = 255;
                else idx[q] = lut[((data[p] >> 3) << 10) | ((data[p + 1] >> 3) << 5) | (data[p + 2] >> 3)];
            }
            var x0 = 0, y0 = 0, rw = W, rh = H, disposal = 2, sub, pixels;
            var wasDiff = !anyTransparent && prevIdx;
            if (wasDiff) {
                var minX = W, minY = H, maxX = -1, maxY = -1, x, y;
                for (y = 0; y < H; y++) for (x = 0; x < W; x++) {
                    q = y * W + x;
                    if (idx[q] !== prevIdx[q]) { if (x < minX) minX = x; if (x > maxX) maxX = x; if (y < minY) minY = y; if (y > maxY) maxY = y; }
                }
                if (maxX < 0) { x0 = 0; y0 = 0; rw = 1; rh = 1; sub = new Uint8Array([255]); }
                else {
                    x0 = minX; y0 = minY; rw = maxX - minX + 1; rh = maxY - minY + 1;
                    sub = new Uint8Array(rw * rh);
                    for (y = 0; y < rh; y++) for (x = 0; x < rw; x++) {
                        q = (y0 + y) * W + x0 + x;
                        sub[y * rw + x] = idx[q] === prevIdx[q] ? 255 : idx[q];
                    }
                }
                disposal = 1;
            } else {
                sub = idx; disposal = anyTransparent ? 2 : 1;
            }
            var delay = Math.max(2, Math.round(anim.frames[fi].delay / 10));
            out.push(33, 249, 4, (disposal << 2) | 1); u16(out, delay); out.push(255, 0);
            out.push(44); u16(out, x0); u16(out, y0); u16(out, rw); u16(out, rh); out.push(0);
            lzwEncode(sub, out);
            prevIdx = idx;
            status("Encoding GIF… " + (fi + 1) + "/" + n);
            fi++; setTimeout(pass2, 0);
        }
        status("Preparing GIF…");
        setTimeout(pass1, 0);
    }

    /* ---------- drawing ---------- */
    function fitCanvas() {
        if (!image) return;
        var edge = anim ? MAX_GIF_EDGE : 2048;
        var scale = Math.min(1, edge / Math.max(image.naturalWidth, image.naturalHeight));
        canvas.width = Math.max(1, Math.round(image.naturalWidth * scale));
        canvas.height = Math.max(1, Math.round(image.naturalHeight * scale));
        byId("meme-dimensions").textContent = canvas.width + " × " + canvas.height + (anim ? " · " + anim.frames.length + " frames" : "");
        var formatNode = byId("meme-format");
        if (formatNode) formatNode.textContent = anim ? "GIF" : "PNG";
        byId("meme-download").textContent = anim ? "Download GIF" : "Download PNG";
        emptyNode.style.display = "none";
        applyDragMode();
        byId("meme-download").disabled = false;
        byId("meme-copy").disabled = false;
        byId("meme-save").disabled = root.getAttribute("data-can-save") !== "1";
        if (byId("meme-done")) byId("meme-done").disabled = false;
        render();
    }
    function wrapCaption(c, value, maxWidth, font) {
        var words = value.split(/\s+/), lines = [], line = "", i, candidate;
        c.font = font;
        for (i = 0; i < words.length; i++) {
            candidate = line ? line + " " + words[i] : words[i];
            if (line && c.measureText(candidate).width > maxWidth) {
                lines.push(line); line = words[i];
            } else line = candidate;
        }
        if (line) lines.push(line);
        return lines;
    }
    function drawCaption(c, raw, position, offset, sizeValue) {
        var value = String(raw || "").trim();
        if (!value) return null;
        var cw = c.canvas.width, ch = c.canvas.height;
        if (byId("meme-uppercase").checked) value = value.toUpperCase();
        var fontFamily = byId("meme-font").value || "Anton";
        var base = Math.max(22, Math.min(cw * 0.105, cw * (Number(sizeValue || 7) / 100)));
        var fontSize = base, maxWidth = cw * 0.92, lines, font, lineHeight, margin, y, i;
        while (fontSize > 15) {
            font = "900 " + Math.round(fontSize) + "px \"" + fontFamily + "\", Impact, \"Arial Black\", sans-serif";
            lines = wrapCaption(c, value, maxWidth, font);
            lineHeight = fontSize * 1.08;
            if (lines.length * lineHeight <= ch * 0.38) break;
            fontSize -= 2;
        }
        font = "900 " + Math.round(fontSize) + "px \"" + fontFamily + "\", Impact, \"Arial Black\", sans-serif";
        lines = wrapCaption(c, value, maxWidth, font);
        lineHeight = fontSize * 1.08;
        margin = Math.max(16, cw * 0.025);
        if (position === "top") y = margin + fontSize;
        else if (position === "bottom") y = ch - margin - (lines.length - 1) * lineHeight;
        else y = (ch - (lines.length - 1) * lineHeight) / 2 + fontSize * 0.34;
        var centerX = cw / 2 + (offset ? offset.x * cw : 0), shiftY = offset ? offset.y * ch : 0;
        y += shiftY;
        c.save();
        c.font = font; c.textAlign = "center"; c.textBaseline = "alphabetic";
        c.lineJoin = "round"; c.lineWidth = Math.max(3, fontSize * 0.12);
        c.strokeStyle = byId("meme-stroke").value || "#000000";
        c.fillStyle = byId("meme-fill").value || "#ffffff";
        var widest = 0;
        for (i = 0; i < lines.length; i++) {
            c.strokeText(lines[i], centerX, y + i * lineHeight, maxWidth);
            c.fillText(lines[i], centerX, y + i * lineHeight, maxWidth);
            widest = Math.max(widest, Math.min(maxWidth, c.measureText(lines[i]).width));
        }
        c.restore();
        var pad = Math.max(6, fontSize * 0.14);
        var top = y - fontSize * 0.92 - pad, bottom = y + (lines.length - 1) * lineHeight + fontSize * 0.26 + pad;
        return { x0: centerX - widest / 2 - pad, x1: centerX + widest / 2 + pad, y0: top, y1: bottom,
                 baseCy: (top + bottom) / 2 - shiftY, offset: offset };
    }
    function offsetFor(row) {
        if (!row._memeOffset) row._memeOffset = { x: 0, y: 0 };
        return row._memeOffset;
    }
    function rebuildOverlay() {
        overlay.width = canvas.width; overlay.height = canvas.height;
        overlayCtx.clearRect(0, 0, overlay.width, overlay.height);
        captionBoxes = [];
        function keep(box) { if (box) captionBoxes.push(box); }
        keep(drawCaption(overlayCtx, byId("meme-top-text").value, "top", offsets.top, byId("meme-top-size").value));
        keep(drawCaption(overlayCtx, byId("meme-bottom-text").value, "bottom", offsets.bottom, byId("meme-bottom-size").value));
        var extraRows = byId("meme-extra-text-list");
        if (extraRows) {
            Array.prototype.forEach.call(extraRows.querySelectorAll(".meme-extra-text-row"), function (row) {
                var input = row.querySelector(".meme-extra-text-input");
                var position = row.querySelector(".meme-extra-text-position");
                var size = row.querySelector(".meme-extra-text-size");
                if (input) keep(drawCaption(overlayCtx, input.value, position ? position.value : "middle", offsetFor(row), size ? size.value : 7));
            });
        }
    }
    // The dashed outline around the caption being hovered or dragged is drawn only on
    // the visible preview (paint with clean=true for exports leaves it out).
    function guideBox() {
        var target = drag ? drag.offset : hoverOffset, i;
        if (!target) return null;
        for (i = captionBoxes.length - 1; i >= 0; i--) if (captionBoxes[i].offset === target) return captionBoxes[i];
        return null;
    }
    function drawGuide() {
        var box = guideBox();
        if (!box) return;
        var lw = Math.max(2, canvas.width / 360), dash = lw * 4;
        ctx.save();
        ctx.lineWidth = lw;
        ctx.setLineDash([dash, dash]);
        ctx.strokeStyle = "rgba(0,0,0,0.85)";
        ctx.strokeRect(box.x0, box.y0, box.x1 - box.x0, box.y1 - box.y0);
        ctx.lineDashOffset = dash;
        ctx.strokeStyle = "rgba(255,255,255,0.95)";
        ctx.strokeRect(box.x0, box.y0, box.x1 - box.x0, box.y1 - box.y0);
        ctx.restore();
    }
    function paint(clean) {
        if (!image) return;
        ctx.clearRect(0, 0, canvas.width, canvas.height);
        if (anim) {
            var frame = anim.frames[anim.cur];
            var pixels = frameCtx.createImageData(anim.width, anim.height);
            pixels.data.set(frame.data);
            frameCtx.putImageData(pixels, 0, 0);
            ctx.drawImage(frameCanvas, 0, 0, canvas.width, canvas.height);
        } else ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
        ctx.drawImage(overlay, 0, 0);
        if (!clean) drawGuide();
    }
    function render() {
        if (!image) return;
        rebuildOverlay();
        paint();
    }
    function queueRender() {
        if (drawQueued) return;
        drawQueued = true;
        window.requestAnimationFrame(function () { drawQueued = false; render(); });
    }
    function startAnim() {
        if (animTimer) { clearTimeout(animTimer); animTimer = 0; }
        if (!anim || encoding) return;
        function tick() {
            if (!anim) return;
            if (canvas.offsetParent !== null) paint();
            animTimer = setTimeout(function () {
                if (!anim) return;
                anim.cur = (anim.cur + 1) % anim.frames.length;
                tick();
            }, anim.frames[anim.cur].delay);
        }
        tick();
    }
    function stopAnim() {
        if (animTimer) { clearTimeout(animTimer); animTimer = 0; }
        anim = null;
    }

    /* ---------- loading ---------- */
    function loadStill(url, label, token) {
        var nextImage = new Image();
        nextImage.onload = function () {
            if (token !== loadToken) return;
            stopAnim();
            image = nextImage;
            fitCanvas();
            setFilenameExtension(".png");
            status("Using " + (label || "image") + ". Captions update the preview automatically.");
        };
        nextImage.onerror = function () { if (token === loadToken) status("That image could not be opened.", true); };
        nextImage.src = url;
    }
    function loadGif(url, label, token) {
        var request = new XMLHttpRequest();
        request.open("GET", url, true);
        request.responseType = "arraybuffer";
        status("Loading " + (label || "GIF") + "…");
        request.onreadystatechange = function () {
            if (request.readyState !== 4 || token !== loadToken) return;
            if (request.status < 200 || request.status >= 300 || !request.response) { loadStill(url, label, token); return; }
            var decoded;
            try { decoded = decodeGif(request.response); }
            catch (error) {
                if (/too many frames|too large/.test(String(error && error.message))) { status(error.message, true); return; }
                loadStill(url, label, token); return;
            }
            if (decoded.frames.length < 2) { loadStill(url, label, token); return; }
            stopAnim();
            frameCanvas.width = decoded.width; frameCanvas.height = decoded.height;
            anim = { width: decoded.width, height: decoded.height, frames: decoded.frames, cur: 0 };
            image = { naturalWidth: decoded.width, naturalHeight: decoded.height };
            fitCanvas();
            setFilenameExtension(".gif");
            startAnim();
            status("Using " + (label || "GIF") + " (" + decoded.frames.length + " frames). Captions are added to every frame.");
        };
        request.onerror = function () { if (token === loadToken) loadStill(url, label, token); };
        request.send(null);
    }
    function setFilenameExtension(ext) {
        var field = byId("meme-filename");
        if (field) field.value = String(field.value || "meme").replace(/\.(png|gif)$/i, "") + ext;
    }
    function loadImageUrl(url, label) {
        if (objectUrl) URL.revokeObjectURL(objectUrl);
        objectUrl = "";
        var token = ++loadToken;
        if (/\.gif(?:$|[?#])/i.test(String(url || "")) || /\.gif$/i.test(String(label || ""))) loadGif(url, label, token);
        else loadStill(url, label, token);
    }
    function uploadLibraryImage(file) {
        if (!file) return;
        if (!/^image\/(png|jpeg|webp|gif)$/i.test(file.type || "")) {
            status("Choose a PNG, JPG, WebP or GIF image.", true); return;
        }
        if (file.size > 64 * 1024 * 1024) { status("Images must be 64 MiB or smaller.", true); return; }
        var form = new FormData();
        form.append("csrf", root.getAttribute("data-csrf") || "");
        form.append("file", file, file.name || "image.png");
        var request = new XMLHttpRequest();
        request.open("POST", "/api/meme-images/upload", true);
        request.upload.onprogress = function (event) {
            if (event.lengthComputable) status("Uploading image to /memes/images… " + Math.round(event.loaded / event.total * 100) + "%");
            else status("Uploading image to /memes/images…");
        };
        request.onreadystatechange = function () {
            if (request.readyState !== 4) return;
            var payload = null;
            try { payload = JSON.parse(request.responseText || "{}"); } catch (_error) {}
            if (request.status >= 200 && request.status < 300 && payload && payload.ok && payload.image) {
                byId("meme-filename").value = (payload.image.name || "meme").replace(/\.[^.]+$/, "") + "-meme.png";
                byId("meme-library-search").value = "";
                loadImageUrl(payload.image.url, payload.image.name);
                refreshLibrary(payload.image.path);
            } else {
                status(payload && payload.error ? payload.error : "Unable to upload image to /memes/images.", true);
            }
        };
        request.onerror = function () { status("Image upload connection failed.", true); };
        status("Uploading image to /memes/images…");
        request.send(form);
    }
    function renderLibrary(items, selectedPath) {
        var container = byId("meme-image-library");
        while (container.firstChild) container.removeChild(container.firstChild);
        if (!items || !items.length) {
            var empty = document.createElement("span");
            empty.className = "meme-library-empty";
            empty.textContent = "No images found. Upload one above or add files in /memes/images.";
            container.appendChild(empty);
            return;
        }
        items.forEach(function (item) {
            var button = document.createElement("button");
            button.type = "button";
            button.className = "meme-image-card" + (item.path === selectedPath ? " is-selected" : "");
            button.setAttribute("role", "listitem");
            button.title = item.name;
            var preview = document.createElement("img");
            preview.src = item.url;
            preview.alt = "";
            preview.loading = "lazy";
            var name = document.createElement("span");
            name.textContent = item.name;
            button.appendChild(preview);
            button.appendChild(name);
            button.addEventListener("click", function () {
                activeImagePath = item.path;
                byId("meme-filename").value = (item.name || "meme").replace(/\.[^.]+$/, "") + "-meme.png";
                loadImageUrl(item.url, item.name);
                renderLibrary(items, activeImagePath);
            });
            container.appendChild(button);
        });
    }
    var libraryItems = [];
    var activeImagePath = "";
    function refreshLibrary(selectPath) {
        var query = String(byId("meme-library-search").value || "").trim();
        var request = new XMLHttpRequest();
        request.open("GET", "/api/meme-images" + (query ? "?q=" + encodeURIComponent(query) : ""), true);
        request.setRequestHeader("Accept", "application/json");
        request.onreadystatechange = function () {
            if (request.readyState !== 4) return;
            var payload = null;
            try { payload = JSON.parse(request.responseText || "{}"); } catch (_error) {}
            if (request.status < 200 || request.status >= 300 || !payload || !payload.ok) {
                status("Unable to load the image library.", true);
                return;
            }
            libraryItems = payload.images || [];
            if (selectPath) activeImagePath = selectPath;
            renderLibrary(libraryItems, activeImagePath);
            if (selectPath) status("Image saved in /memes/images and selected for your meme.");
        };
        request.onerror = function () { status("Unable to load the image library.", true); };
        request.send(null);
    }
    imageInput.addEventListener("change", function () {
        uploadLibraryImage(this.files && this.files[0]);
        this.value = "";
    });
    byId("meme-library-refresh").addEventListener("click", function () { refreshLibrary(); });
    byId("meme-library-search").addEventListener("input", function () { refreshLibrary(); });
    // Repaint the canvas immediately as captions and styling are edited. Without
    // these listeners the preview only updated when a new source image loaded.
    ["meme-top-text", "meme-bottom-text", "meme-top-size", "meme-bottom-size", "meme-font", "meme-fill", "meme-stroke", "meme-uppercase"].forEach(function (id) {
        var control = byId(id);
        if (!control) return;
        function updateCaptionSize() {
            var output = byId(id + "-value");
            if (output) output.textContent = control.value;
        }
        control.addEventListener("input", function () { updateCaptionSize(); queueRender(); });
        control.addEventListener("change", function () { updateCaptionSize(); queueRender(); });
    });

    // Click and drag captions on the preview. Pointer events cover mouse, touch and pen.
    var dragToggle = byId("meme-drag-enabled"), resetButton = byId("meme-reset-positions");
    function dragEnabled() { return !dragToggle || dragToggle.checked; }
    function applyDragMode() {
        // touch-action none lets a finger drag a caption instead of scrolling the page.
        canvas.style.touchAction = image && dragEnabled() ? "none" : "";
        if (!dragEnabled()) { hoverOffset = null; canvas.style.cursor = ""; queueRender(); }
    }
    function pointerToCanvas(event) {
        var rect = canvas.getBoundingClientRect();
        if (!rect.width || !rect.height || !canvas.width || !canvas.height) return null;
        // The canvas is letterboxed (object-fit: contain), so map through the fitted image area.
        var scale = Math.min(rect.width / canvas.width, rect.height / canvas.height);
        var left = rect.left + (rect.width - canvas.width * scale) / 2;
        var top = rect.top + (rect.height - canvas.height * scale) / 2;
        return { x: (event.clientX - left) / scale, y: (event.clientY - top) / scale, scale: scale };
    }
    function captionAt(point) {
        var slop = 8 / Math.max(0.05, point.scale), i, box;
        for (i = captionBoxes.length - 1; i >= 0; i--) {
            box = captionBoxes[i];
            if (point.x >= box.x0 - slop && point.x <= box.x1 + slop && point.y >= box.y0 - slop && point.y <= box.y1 + slop) return box;
        }
        return null;
    }
    function clamp(value, low, high) { return Math.max(low, Math.min(high, value)); }
    canvas.addEventListener("pointerdown", function (event) {
        if (!image || !dragEnabled() || (event.pointerType === "mouse" && event.button !== 0)) return;
        var point = pointerToCanvas(event), hit = point && captionAt(point);
        if (!hit) return;
        drag = { offset: hit.offset, pointerId: event.pointerId, startX: point.x, startY: point.y,
                 originX: hit.offset.x, originY: hit.offset.y, baseCy: hit.baseCy, moved: false };
        try { canvas.setPointerCapture(event.pointerId); } catch (_error) {}
        canvas.style.cursor = "grabbing";
        event.preventDefault();
        queueRender();
    });
    canvas.addEventListener("pointermove", function (event) {
        var point = pointerToCanvas(event);
        if (!point) return;
        if (drag) {
            if (event.pointerId !== drag.pointerId) return;
            var nextX = drag.originX + (point.x - drag.startX) / canvas.width;
            var nextY = drag.originY + (point.y - drag.startY) / canvas.height;
            // Keep the caption's centre on the image so it can't be lost off the edge.
            drag.offset.x = clamp(nextX, -0.5, 0.5);
            drag.offset.y = clamp(nextY, -drag.baseCy / canvas.height, (canvas.height - drag.baseCy) / canvas.height);
            drag.moved = true;
            event.preventDefault();
            queueRender();
            return;
        }
        if (!image || !dragEnabled()) return;
        var hit = captionAt(point), nextHover = hit ? hit.offset : null;
        canvas.style.cursor = hit ? "grab" : "";
        if (nextHover !== hoverOffset) { hoverOffset = nextHover; queueRender(); }
    });
    function endDrag(event) {
        if (!drag || (event && event.pointerId !== drag.pointerId)) return;
        var moved = drag.moved;
        try { canvas.releasePointerCapture(drag.pointerId); } catch (_error) {}
        drag = null;
        canvas.style.cursor = hoverOffset ? "grab" : "";
        if (moved) status("Caption moved. Drag it again to fine-tune, or use Reset positions.");
        queueRender();
    }
    canvas.addEventListener("pointerup", endDrag);
    canvas.addEventListener("pointercancel", endDrag);
    canvas.addEventListener("lostpointercapture", endDrag);
    canvas.addEventListener("pointerleave", function () {
        if (drag || !hoverOffset) return;
        hoverOffset = null; canvas.style.cursor = ""; queueRender();
    });
    if (dragToggle) dragToggle.addEventListener("change", applyDragMode);
    function resetPositions() {
        offsets.top = { x: 0, y: 0 }; offsets.bottom = { x: 0, y: 0 };
        var rows = byId("meme-extra-text-list");
        if (rows) Array.prototype.forEach.call(rows.querySelectorAll(".meme-extra-text-row"), function (row) { row._memeOffset = { x: 0, y: 0 }; });
        drag = null; hoverOffset = null;
        status("Caption positions reset.");
        queueRender();
    }
    if (resetButton) resetButton.addEventListener("click", resetPositions);

    // Additional text layers are real canvas captions, not decorative controls.
    // Each layer has its own text and vertical placement and is included in PNG/chat exports.
    var addTextButton = byId("meme-add-text");
    var extraTextList = byId("meme-extra-text-list");
    function addTextLayer() {
        if (!extraTextList) return;
        if (extraTextList.querySelectorAll(".meme-extra-text-row").length >= 8) {
            status("You can add up to 8 extra text layers.", true);
            return;
        }
        var row = document.createElement("div");
        row.className = "meme-extra-text-row";
        var input = document.createElement("input");
        input.type = "text";
        input.maxLength = 180;
        input.className = "meme-extra-text-input";
        input.placeholder = "Type your text";
        input.setAttribute("aria-label", "Additional meme text");
        var position = document.createElement("select");
        position.className = "meme-extra-text-position";
        position.setAttribute("aria-label", "Text position");
        [["middle", "Middle"], ["top", "Top"], ["bottom", "Bottom"]].forEach(function (choice) {
            var option = document.createElement("option");
            option.value = choice[0]; option.textContent = choice[1];
            position.appendChild(option);
        });
        var remove = document.createElement("button");
        remove.type = "button";
        remove.className = "quiet-button meme-extra-text-remove";
        remove.textContent = "Remove";
        remove.setAttribute("aria-label", "Remove text layer");
        var sizeControl = document.createElement("input");
        sizeControl.type = "range";
        sizeControl.min = "3";
        sizeControl.max = "12";
        sizeControl.value = "7";
        sizeControl.className = "meme-extra-text-size";
        sizeControl.setAttribute("aria-label", "Text layer size");
        var sizeLabel = document.createElement("label");
        sizeLabel.className = "meme-extra-text-size-control";
        var sizeLabelText = document.createElement("span");
        sizeLabelText.textContent = "Size";
        var sizeOutput = document.createElement("output");
        sizeOutput.textContent = sizeControl.value;
        sizeLabel.appendChild(sizeLabelText);
        sizeLabel.appendChild(sizeControl);
        sizeLabel.appendChild(sizeOutput);
        row.appendChild(input); row.appendChild(position); row.appendChild(remove); row.appendChild(sizeLabel);
        extraTextList.appendChild(row);
        input.addEventListener("input", queueRender);
        sizeControl.addEventListener("input", function () { sizeOutput.textContent = sizeControl.value; queueRender(); });
        sizeControl.addEventListener("change", function () { sizeOutput.textContent = sizeControl.value; queueRender(); });
        position.addEventListener("change", function () {
            row._memeOffset = { x: 0, y: 0 };
            queueRender();
        });
        remove.addEventListener("click", function () {
            if (row.parentNode) row.parentNode.removeChild(row);
            queueRender();
        });
        input.focus();
        queueRender();
    }
    if (addTextButton) addTextButton.addEventListener("click", addTextLayer);
    refreshLibrary();
    function loadAntonFont() {
        if (document.fonts && typeof document.fonts.load === "function") {
            document.fonts.load('900 42px "Anton"').then(function () { queueRender(); }).catch(function () {});
        }
    }
    if (document.head && !document.getElementById("filed-anton-fonts")) {
        var antonStylesheet = document.createElement("link");
        antonStylesheet.id = "filed-anton-fonts";
        antonStylesheet.rel = "stylesheet";
        antonStylesheet.href = "https://fonts.googleapis.com/css2?family=Anton&display=swap";
        antonStylesheet.onload = loadAntonFont;
        document.head.appendChild(antonStylesheet);
    } else loadAntonFont();
    function safeFilename() {
        var ext = anim ? ".gif" : ".png";
        var name = String(byId("meme-filename").value || "meme" + ext).replace(/[\\/\0-\x1f]/g, "-").trim();
        name = name.replace(/\.(png|gif)$/i, "");
        if (!name) name = "meme";
        return name.substring(0, 96) + ext;
    }
    function exportPng(done) {
        if (!image) { status("Choose an image first.", true); return; }
        paint(true);
        canvas.toBlob(function (blob) {
            if (!blob) { status("Unable to export this image.", true); return; }
            done(blob);
        }, "image/png");
        paint();
    }
    function exportBlob(done) {
        if (!image) { status("Choose an image first.", true); return; }
        if (!anim) { exportPng(done); return; }
        if (encoding) { status("Still encoding the GIF…"); return; }
        encodeGifBlob(done);
    }
    byId("meme-download").addEventListener("click", function () {
        exportBlob(function (blob) {
            var url = URL.createObjectURL(blob), link = document.createElement("a");
            link.href = url; link.download = safeFilename();
            // A synthetic download click is attached to body, outside the chat
            // utility tray. Keep it from being mistaken for an outside click.
            link.addEventListener("click", function (event) {
                if (event && event.stopPropagation) event.stopPropagation();
            }, false);
            document.body.appendChild(link); link.click();
            document.body.removeChild(link); window.setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
            status(anim ? "GIF downloaded." : "PNG downloaded.");
        });
    });
    byId("meme-copy").addEventListener("click", function () {
        exportPng(function (blob) {
            if (anim) status("The clipboard can't hold animated GIFs, so the current frame was copied as a PNG. Use Download GIF or Save to Filed for the animation.");
            if (navigator.clipboard && window.ClipboardItem && navigator.clipboard.write) {
                var item = new ClipboardItem({"image/png": blob});
                navigator.clipboard.write([item]).then(function () { if (!anim) status("Image copied to clipboard."); }, function () { status("Clipboard access was blocked. Use Download PNG instead.", true); });
            } else status("Image clipboard is not supported here. Use Download PNG instead.", true);
        });
    });
    var doneButton = byId("meme-done");
    if (doneButton) {
        doneButton.addEventListener("click", function () {
            if (!image || doneButton.disabled) {
                if (!image) status("Choose an image first.", true);
                return;
            }
            doneButton.disabled = true;
            status("Adding meme to your chat message…");
            exportBlob(function (blob) {
                var filename = safeFilename();
                var file;
                try { file = new File([blob], filename, {type: blob.type || "image/png", lastModified: Date.now()}); }
                catch (error) {
                    blob.name = filename;
                    file = blob;
                }
                var complete = function (ok, message) {
                    doneButton.disabled = false;
                    if (ok) status("Meme added to your message. Press Send to share it.");
                    else status(message || "Unable to attach the meme to chat.", true);
                };
                var detail = {file: file, complete: complete};
                var event;
                try { event = new CustomEvent("filed:meme-done", {detail: detail}); }
                catch (error) {
                    event = document.createEvent("CustomEvent");
                    event.initCustomEvent("filed:meme-done", true, true, detail);
                }
                document.dispatchEvent(event);
            });
        });
    }
    byId("meme-save").addEventListener("click", function () {
        if (root.getAttribute("data-can-save") !== "1") return;
        exportBlob(function (blob) {
            var form = new FormData();
            form.append("csrf", root.getAttribute("data-csrf") || "");
            form.append("path", root.getAttribute("data-save-path") || "");
            form.append("file", blob, safeFilename());
            var request = new XMLHttpRequest(); request.open("POST", "/upload", true);
            request.onreadystatechange = function () {
                if (request.readyState !== 4) return;
                if (request.status >= 200 && request.status < 300) status("Meme saved to /memes/images/edited.");
                else status("Unable to save meme. " + (request.statusText || "Upload failed."), true);
            };
            request.onerror = function () { status("Upload connection failed.", true); };
            status("Saving meme to Filed..."); request.send(form);
        });
    });
    window.addEventListener("beforeunload", function () { if (objectUrl) URL.revokeObjectURL(objectUrl); });
}());

import unittest
from pathlib import Path

from filed import server as filed_server

ROOT = Path(__file__).parents[1]
JS = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")


class MemeCaptionDraggingTests(unittest.TestCase):
    def test_widget_offers_drag_toggle_and_reset(self):
        html = filed_server.meme_creator_widget_html("token", "memes/images/edited", True)
        self.assertIn('id="meme-drag-enabled" type="checkbox" checked', html)
        self.assertIn('id="meme-reset-positions"', html)
        self.assertIn("Click and drag any caption on the preview to move it.", html)

    def test_captions_are_dragged_with_pointer_events_on_the_canvas(self):
        for event in ("pointerdown", "pointermove", "pointerup", "pointercancel", "lostpointercapture", "pointerleave"):
            self.assertIn('canvas.addEventListener("%s"' % event, JS)
        self.assertIn("setPointerCapture", JS)
        self.assertIn("releasePointerCapture", JS)
        # Touch needs touch-action none or the page scrolls instead of moving the caption.
        self.assertIn('canvas.style.touchAction = image && dragEnabled() ? "none" : ""', JS)

    def test_pointer_math_accounts_for_the_letterboxed_canvas(self):
        self.assertIn("function pointerToCanvas(event)", JS)
        self.assertIn("Math.min(rect.width / canvas.width, rect.height / canvas.height)", JS)

    def test_offsets_are_fractions_of_the_image_and_clamped_on_the_image(self):
        self.assertIn("offsets = { top: { x: 0, y: 0 }, bottom: { x: 0, y: 0 } }", JS)
        self.assertIn("offset.x * cw", JS)
        self.assertIn("offset.y * ch", JS)
        self.assertIn("clamp(nextX, -0.5, 0.5)", JS)
        self.assertIn("-drag.baseCy / canvas.height", JS)

    def test_every_caption_kind_can_be_dragged(self):
        self.assertIn('drawCaption(overlayCtx, byId("meme-top-text").value, "top", offsets.top, byId("meme-top-size").value)', JS)
        self.assertIn('drawCaption(overlayCtx, byId("meme-bottom-text").value, "bottom", offsets.bottom, byId("meme-bottom-size").value)', JS)
        self.assertIn("offsetFor(row)", JS)
        self.assertIn("row._memeOffset = { x: 0, y: 0 };", JS)

    def test_outline_is_preview_only_and_never_exported(self):
        self.assertIn("function paint(clean)", JS)
        self.assertIn("if (!clean) drawGuide();", JS)
        # PNG export and every GIF frame grab render without the outline.
        self.assertIn("anim.cur = i; paint(true);", JS)
        export = JS[JS.index("function exportPng(done)"):JS.index("function exportBlob(done)")]
        self.assertIn("paint(true);", export)
        self.assertLess(export.index("paint(true);"), export.index("canvas.toBlob"))

    def test_reset_positions_restores_every_caption(self):
        reset = JS[JS.index("function resetPositions()"):JS.index("if (resetButton)")]
        self.assertIn("offsets.top = { x: 0, y: 0 }", reset)
        self.assertIn("offsets.bottom = { x: 0, y: 0 }", reset)
        self.assertIn("row._memeOffset = { x: 0, y: 0 }", reset)

    def test_release_is_versioned_so_browsers_refetch_the_script(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('src="/assets/meme-maker.js"', server)
        self.assertIn("ASSET_CACHE_KEY = _asset_cache_key()", server)
        self.assertIn('perf.version_assets(data.decode("utf-8"), ASSET_CACHE_KEY)', server)


if __name__ == "__main__":
    unittest.main()

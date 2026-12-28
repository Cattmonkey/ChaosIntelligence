"""The portable renderer shares local, responsive styles with the OpenUI preview."""
import unittest
from pathlib import Path

from chaos import Framework

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


WEB = Path(__file__).resolve().parents[1] / 'web'
REPORT = '''root = Stack([
    Heading("Progress",1),
    Stack([Metric("Checked","12"),Metric("Verified","10")],"row"),
    Card("Sources",[Table(["Name","Count"],[["B",2],["A",1]]),BarChart("Results",["A","B"],[1,2])]),
    Tabs([Tab("First",[Text("Report")]),Tab("Next",[Text("Detail")])])
])'''
SLIDES = 'root = Slides([Slide("One",[Text("Overview")]),Slide("Two",[Text("Detail")])])'


def export(source, kind='report'):
    return Framework.ui_export(Framework.ui_compile(source, kind=kind), format='html')['content']


class ArtifactStyleTests(unittest.TestCase):
    def test_portable_document_embeds_local_styles_only(self):
        document = export(REPORT)
        self.assertIn((WEB / 'artifacts.css').read_text(encoding='utf-8'), document)
        self.assertIn((WEB / 'artifact-table.js').read_text(encoding='utf-8'), document)
        self.assertNotIn('@import', document)
        self.assertNotIn('<link', document)
        graph = export('root = NetworkGraph("Graph",[{id:"a",label:"A",status:"running"}],[],"radial","light")', 'page')
        self.assertIn((WEB / 'runtime-network.css').read_text(encoding='utf-8'), graph)
        self.assertIn('ui-network-theme-light"', graph)
        self.assertIn('ui-network-node status-running"', graph)
        self.assertNotIn('@import', graph)

    @unittest.skipUnless(sync_playwright, 'Playwright unavailable')
    def test_offline_sort_stable_numeric_and_nulls_last(self):
        document = export('root = Table(["Name","Count"],[["B",2],["D",null],["A",2],["E",1.25],["C",-10]])')
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.set_content(document)
                for column, order, arrow, names in [
                    (1, 'ascending', '↑', 'CEBAD'), (1, 'descending', '↓', 'BAECD'),
                    (0, 'ascending', '↑', 'ABCDE'), (1, 'ascending', '↑', 'CEBAD')
                ]:
                    header = page.locator('th').nth(column)
                    header.locator('button').press('Enter')
                    self.assertEqual(page.locator('th[aria-sort]').count(), 1)
                    self.assertEqual(header.get_attribute('aria-sort'), order)
                    self.assertEqual(page.locator('button[data-dir]').count(), 1)
                    self.assertIn(arrow, header.locator('.ui-sort-arrow').evaluate(
                        'n=>getComputedStyle(n,"::after").content'))
                    self.assertEqual(page.locator('tbody td:first-child').all_text_contents(), list(names))
                    self.assertEqual(page.locator('td[data-null]').inner_text(), '—')
            finally:
                browser.close()

    @unittest.skipUnless(sync_playwright, 'Playwright unavailable')
    def test_offline_responsive_theme_motion_controls_and_print(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page(color_scheme='dark', viewport={'width': 1080, 'height': 840})
                page.set_content(export(REPORT))
                surface = page.locator('.ui-artifact-preview')
                metrics = page.locator('.ui-metric')
                self.assertEqual(metrics.first.bounding_box()['y'], metrics.last.bounding_box()['y'])
                self.assertEqual(surface.evaluate('n=>getComputedStyle(n).colorScheme'), 'dark')
                self.assertEqual(page.locator('.ui-chart-bar').first.evaluate(
                    'n=>Math.round(100*n.offsetWidth/n.parentElement.offsetWidth)'), 50)
                page.get_by_role('button', name='Name').click()
                self.assertEqual(page.locator('tbody td').first.inner_text(), 'A')
                page.get_by_role('tab', name='Next').click()
                self.assertEqual(page.locator('[role=tabpanel]:visible').inner_text(), 'Detail')
                page.emulate_media(color_scheme='light', reduced_motion='reduce')
                self.assertEqual(surface.evaluate('n=>getComputedStyle(n).colorScheme'), 'light')
                self.assertEqual(surface.evaluate('n=>getComputedStyle(n,"::before").animationName'), 'none')
                page.set_viewport_size({'width': 360, 'height': 840})
                self.assertLess(metrics.first.bounding_box()['y'], metrics.last.bounding_box()['y'])
                self.assertTrue(page.evaluate('document.documentElement.scrollWidth<=innerWidth'))
                page.emulate_media(media='print')
                self.assertEqual(page.locator('[role=tabpanel]:visible').count(), 2)
                self.assertTrue(page.get_by_text('Name').is_visible())
                page.emulate_media(media='screen')
                page.set_content(export(SLIDES, 'slides'))
                page.get_by_role('button', name='Next').click()
                self.assertEqual(page.locator('.ui-slide:visible h2').inner_text(), 'Two')
                page.emulate_media(media='print')
                self.assertEqual(page.locator('.ui-slide:visible').count(), 2)
                self.assertFalse(page.locator('.ui-slide-controls').is_visible())
            finally:
                browser.close()

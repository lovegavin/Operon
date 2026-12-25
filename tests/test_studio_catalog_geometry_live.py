"""Live, localized selector geometry for docs/protocol/operator-library.md."""

import json

import pytest

from test_studio_analysis_live import live_studio, studio_chrome
from test_studio_operator_catalog_live import official_library, tables


GEOMETRY = r"""/* canvas */
  const frame = document.querySelector('iframe'), win = doc.defaultView;
  const buttons = () => [...doc.querySelectorAll('#canvas-sources [data-source]')];
  const lang = doc.querySelector('#lang'), samples = [];
  await wait('official catalog', () => buttons().length === 3);

  function measure(button, zoom) {
    const count = button.querySelector('strong');
    const box = button.getBoundingClientRect(), number = count.getBoundingClientRect();
    const title = doc.createRange();
    title.selectNodeContents(button);
    title.setEndBefore(count);
    const label = title.getBoundingClientRect();
    return {
      source:button.dataset.source, label:title.toString().trim(), count:Number(count.textContent),
      shown:count.checkVisibility() && label.width > 0 && number.width > 0,
      top:(label.top - box.top) / zoom, bottom:(box.bottom - number.bottom) / zoom,
      gap:(number.top - label.bottom) / zoom, baseline:number.bottom / zoom,
      side:Math.min(label.left - box.left, box.right - label.right,
                    number.left - box.left, box.right - number.right) / zoom,
      overflow:Math.max(button.scrollHeight - button.clientHeight, button.scrollWidth - button.clientWidth)
    };
  }

  for (const locale of ['zh', 'en']) {
    lang.value = locale;
    lang.dispatchEvent(new win.Event('change', {bubbles:true}));
    await wait('translated catalog', () => doc.documentElement.lang.startsWith(locale) && buttons().length === 3);
    for (const [width, height, zoom] of [[1536,960,1.25], [1440,900,1], [1280,800,1.5],
                                         [1024,768,1], [981,720,1.25], [768,1024,.8],
                                         [661,800,1.25], [390,844,1]]) {
      frame.width = width;
      frame.height = height;
      doc.documentElement.style.zoom = zoom;
      for (const source of ['installed', 'operators', 'readers']) {
        buttons().find(button => button.dataset.source === source).click();
        await doc.fonts.ready;
        await new Promise(resolve => win.requestAnimationFrame(resolve));
        const active = doc.querySelector('#canvas-sources [aria-pressed="true"]');
        check(active?.dataset.source === source && win.innerWidth === width, 'rendered source and viewport');
        samples.push({locale, width, zoom, source, tabs:buttons().map(button => measure(button, zoom))});
      }
    }
  }
  await observe({samples});
"""


@pytest.mark.parametrize('live_studio', [GEOMETRY], indirect=True, ids=['bilingual'])
def test_canvas_catalog_titles_and_counts_fit(official_library, live_studio, record_property):
    listing, _ = official_library
    index = listing['official_catalog']
    expected = [len(listing['operators']), len(index['operators']), len(index['readers'])]
    labels = {'zh': ['可编排', '官方原库', '读取器'], 'en': ['Available', 'Originals', 'Readers']}
    seen = live_studio[0].get(timeout=45)
    assert 'samples' in seen, seen
    record_property('canvas_catalog_geometry', json.dumps(seen, ensure_ascii=False))
    assert len(seen['samples']) == 2 * 8 * 3
    for sample in seen['samples']:
        tabs = sample['tabs']
        assert [tab['source'] for tab in tabs] == ['installed', 'operators', 'readers']
        assert [tab['label'] for tab in tabs] == labels[sample['locale']]
        assert [tab['count'] for tab in tabs] == expected
        bottoms = [tab['baseline'] for tab in tabs]
        assert max(bottoms) - min(bottoms) <= 1, sample
        for tab in tabs:
            assert tab['shown'] and tab['overflow'] <= 1, sample
            assert min(tab['top'], tab['bottom']) >= 3, sample
            assert tab['gap'] >= 0 and tab['side'] >= -0.5, sample

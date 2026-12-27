// Run from a device connected to the private Hub, with Playwright and Chromium.
// Each case uses a fresh browser context. Never send prompts or vote on a model.
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const base = 'https://mobile-dev.tail55f864.ts.net';
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.CHROMIUM || undefined });
  const errors = [];
  async function createPage(route) {
    const page = await browser.newPage({
      viewport: { width: Number(process.env.VIEW_WIDTH || 1024), height: 850 },
      hasTouch: true,
      baseURL: base,
    });
    page.setDefaultTimeout(9000);
    page.on('pageerror', (e) => {
      errors.push([route, e.name]);
    });
    await page.goto(route, { waitUntil: 'domcontentloaded', timeout: 20000 });
    return page;
  }
  try {
    let count = 0,
      failures = 0;
    async function test(route, action) {
      if (process.env.ONLY && !new RegExp(process.env.ONLY).test(route)) return;
      let p;
      try {
        p = await createPage(route);
        const first = (s) => p.locator(s).first();
        const show = async (s) => first(s).waitFor({ state: 'visible' });
        const click = async (s) => (process.env.TAP ? first(s).tap() : first(s).click());
        const value = async (s) => first(s).inputValue();
        const change = async (s, index = 1) => {
          await first(s).selectOption({ index });
        };
        const current = () => p.url();
        const settle = async () => p.waitForTimeout(140);
        const visit = async (direction, address) => {
          await p[direction]({ waitUntil: 'domcontentloaded' });
          await settle();
          assert.equal(p.url(), address, 'history destination ' + direction);
        };
        async function check(trigger, visible, before, after, refresh = true) {
          await show(visible);
          await settle();
          const a = current();
          await trigger();
          await settle();
          const b = current();
          assert.notEqual(a, b, 'URL unchanged');
          await after();
          await visit('goBack', a);
          await before();
          await visit('goForward', b);
          await after();
          if (refresh) {
            await p.reload({ waitUntil: 'domcontentloaded', timeout: 20000 });
            await settle();
            await after();
            assert.equal(current(), b, 'Reload address');
          }
          count++;
        }
        await action({ p, show, click, value, change, current, check, first, settle });
        console.log('PASS', route);
      } catch (e) {
        failures++;
        console.log('FAIL', route, e.message.split('\n').slice(0, 2).join(' ').slice(0, 200));
      } finally {
        await p?.close();
      }
    }
    const checks = [
      [
        '/photos/',
        async ({ check, click, show }) => {
          await check(
            () => click('nav [data-act="page:folders"]'),
            'nav [data-act="page:photos"].current',
            () => show('nav [data-act="page:photos"].current'),
            () => show('nav [data-act="page:folders"].current'),
          );
          await check(
            () => click('nav [data-act="page:books"]'),
            'nav [data-act="page:folders"].current',
            () => show('nav [data-act="page:folders"].current'),
            () => show('nav [data-act="page:books"].current'),
          );
        },
      ],
      [
        '/roblox/',
        async ({ check, change, value, p, show }) => {
          await p.waitForFunction(() => document.querySelector('#global-game')?.options.length > 1);
          await check(
            () => change('#global-game'),
            '#global-game',
            async () => assert.equal(await value('#global-game'), ''),
            async () =>
              await p.waitForFunction(() => document.querySelector('#global-game')?.selectedIndex > 0),
          );
        },
      ],
      [
        '/roblox-sites/',
        async ({ check, change, value, p, show, click, first }) => {
          await show('#results article');
          await check(
            () => change('#project'),
            '#project',
            async () => assert.equal(await value('#project'), ''),
            async () => await p.waitForFunction(() => document.querySelector('#project')?.selectedIndex > 0),
          );
          await change('#project', 0);
          await show('#results article');
          const deckLink = p.locator('a.action', { hasText: 'Review models' }).first();
          if (await deckLink.count()) {
            await deckLink.click();
            await show('.deck');
            if (await first('.deck .next').isEnabled()) {
              const initial = await first('.position').textContent();
              await check(
                () => click('.deck .next'),
                '.deck .next',
                async () => assert.equal(await first('.position').textContent(), initial),
                async () => assert.notEqual(await first('.position').textContent(), initial),
              );
            }
          }
        },
      ],
      [
        '/atdl/study',
        async ({ check, click, first, change, value }) => {
          const card = async (index) =>
            assert.equal(await first('[data-current-card]').textContent(), String(index));
          await check(
            () => click('[data-next-card]'),
            '[data-next-card]',
            () => card(1),
            () => card(2),
          );
          await check(
            () => change('[data-topic-filter]'),
            '[data-topic-filter]',
            () => card(2),
            async () => {
              await card(1);
              assert.ok(await value('[data-topic-filter]'));
            },
          );
        },
      ],

      [
        '/thesis/',
        async ({ check, show, click }) => {
          await check(
            () => click('[data-question="answer-spike"]'),
            '[data-question="answer-claim"]',
            () => show('#answer-claim'),
            () => show('#answer-spike'),
          );
        },
      ],
      [
        '/thesis/topics',
        async ({ check, show, click, change, first }) => {
          await check(
            () => click('[data-activity-group=model]'),
            '[data-activity-group=model]',
            () => show('[data-activity-group=start][aria-pressed=true]'),
            () => show('[data-activity-group=model][aria-pressed=true]'),
          );
          const select = '[data-brief-choose]';
          if (await first(select).isVisible()) {
            const idx = async (n) => assert.equal(await first(select).evaluate((e) => e.selectedIndex), n);
            await check(
              () => change(select),
              select,
              () => idx(0),
              () => idx(1),
            );
          }
        },
      ],
      [
        '/thesis/tour',
        async ({ check, show, click }) => {
          await check(
            () => click('[data-hop="1"]'),
            '[data-hop="0"][aria-current]',
            () => show('[data-hop="0"][aria-current]'),
            () => show('[data-hop="1"][aria-current]'),
          );
        },
      ],
      [
        '/thesis/study',
        async ({ check, click, show, first }) => {
          const card = async (index) =>
            assert.equal(await first('[data-current-card]').textContent(), String(index));
          await check(
            () => click('[data-next-card]'),
            '[data-next-card]',
            () => card(1),
            () => card(2),
          );
          await check(
            () => click('[data-round-mode=all]'),
            '[data-round-mode=all]',
            () => show('[data-round-mode=quick][aria-pressed=true]'),
            () => show('[data-round-mode=all][aria-pressed=true]'),
          );
        },
      ],
      [
        '/concepts/',
        async ({ check, click, show, first, p }) => {
          await check(
            () => click('[data-filter=Learning]'),
            '[data-filter=All]',
            () => show('[data-filter=All][aria-pressed=true]'),
            () => show('[data-filter=Learning][aria-pressed=true]'),
          );
          await check(
            () => click('.concept-card'),
            '.concept-card',
            () => show('[data-filter=Learning][aria-pressed=true]'),
            () => show('#understood'),
          );
        },
      ],
      [
        '/cookbook/',
        async ({ check, click, show }) => {
          await check(
            () => click('.filter-row button:nth-child(2)'),
            '.filter-row button',
            () => show('.filter-row button:first-child.active'),
            () => show('.filter-row button:nth-child(2).active'),
          );
          await check(
            () => click('a[href^="#/recipes/"]'),
            'a[href^="#/recipes/"]',
            () => show('.filter-row button:nth-child(2).active'),
            () => show('.back-link'),
          );
        },
      ],
      [
        '/media/',
        async ({ show, click, check }) => {
          await check(
            () => click('a[href="/"]'),
            'a[href="/"]',
            () => show('a[href*="radarr/"]'),
            () => show('#apps'),
          );
        },
      ],
      [
        '/downloads/',
        async ({ show, click, check }) => {
          await check(
            () => click('a[href="/"]'),
            'a[href="/"]',
            () => show('#status'),
            () => show('#apps'),
          );
        },
      ],

      [
        '/',
        async ({ p, check, click, show, change, value, first }) => {
          await show('#apps[aria-busy=false]');
          await check(
            () => change('#app-category'),
            '#app-category',
            async () => assert.equal(await value('#app-category'), ''),
            async () => assert.ok(await value('#app-category')),
          );
          await check(
            () => click('#reorder'),
            '#reorder',
            () => show('#reorder[aria-pressed=false]'),
            () => show('#reorder[aria-pressed=true]'),
          );
          await check(
            () => click('#timeouts'),
            '#timeouts:enabled',
            () => first('#timeout-dialog').waitFor({ state: 'hidden' }),
            () => show('#timeout-dialog[open]'),
          );
        },
      ],
      [
        '/games/',
        async ({ check, click, show }) => {
          await check(
            () => click('#batches button:nth-child(2)'),
            '#batches .active',
            () => show('#batches .active:first-child'),
            () => show('#batches .active:nth-child(2)'),
          );
        },
      ],
      [
        '/manga/',
        async ({ check, click, show, first, p, current, settle }) => {
          await show('#settings:enabled');
          const old = await first('#tabs [aria-pressed=true]').getAttribute('data-filter');
          const next = old === 'all' ? 'unread' : 'all';
          const active = (t) => '#tabs [data-filter="' + t + '"][aria-pressed=true]';
          await check(
            () => click('#tabs [data-filter="' + next + '"]'),
            active(old),
            () => show(active(old)),
            () => show(active(next)),
          );
          await check(
            () => click('#settings'),
            '#settings:enabled',
            () => first('#settings-dialog').waitFor({ state: 'hidden' }),
            () => show('#settings-dialog[open]'),
          );
          await p.keyboard.press('Escape');
          await settle();
          await show(active(next));
          assert.ok(!current().includes('panel='));
        },
      ],
      [
        '/calendar/',
        async ({ check, click, show, first, value }) => {
          await check(
            () => click('#monthViewButton'),
            '#app:not([inert])',
            () => show('#yearViewButton[aria-pressed=true]'),
            () => show('#monthViewButton[aria-pressed=true]'),
          );
          const m = await value('#monthInput');
          await check(
            () => click('#nextMonthButton'),
            '#monthInput',
            async () => assert.equal(await value('#monthInput'), m),
            async () => assert.notEqual(await value('#monthInput'), m),
          );
          await check(
            () => click('[data-tab=events]'),
            '[data-tab=main]',
            () => show('[data-tab=main][aria-pressed=true]'),
            () => show('[data-tab=events][aria-pressed=true]'),
          );
        },
      ],
      [
        '/codex/',
        async ({ p, check, click, show, first, settle, current }) => {
          const el = '.kanban-card:visible [data-open-item]';
          await show(el);
          const drawer = '#item-drawer';
          const hidden = () => first(drawer).waitFor({ state: 'hidden' });
          await check(
            () => click(el),
            el,
            hidden,
            () => show(drawer + '[open]'),
            false,
          );
          const area = first(drawer + ' textarea');
          if ((await area.count()) && (await area.isVisible())) {
            await area.fill('draft remains local');
            await p.goBack();
            await hidden();
            await p.goForward();
            await show(drawer + '[open]');
            assert.equal(await area.inputValue(), 'draft remains local');
            assert.ok(!current().includes('draft'));
            await area.clear();
          }
          await p.reload({ waitUntil: 'domcontentloaded' });
          await show(drawer + '[open]');
          await click('[data-close-item]');
          await hidden();
          await settle();
          assert.ok(!current().includes('panel='));
          await check(
            () => click('.queue-compose > summary'),
            '.queue-compose',
            () => show('.queue-compose:not([open])'),
            () => show('.queue-compose[open]'),
          );
          await first('#quick-repository').press('/');
          await show('#project-finder[open]');
          await p.keyboard.press('Escape');
          await settle();
          await check(
            () => click('[data-project-search]'),
            '[data-project-search]',
            () => first('#project-finder').waitFor({ state: 'hidden' }),
            () => show('#project-finder[open]'),
          );
        },
      ],
      [
        '/playtests/',
        async ({ check, click, show, first }) => {
          await check(
            () => click('#drop summary'),
            '#drop summary',
            () => show('#drop:not([open])'),
            () => show('#drop[open]'),
          );
          if (await first('#jobs details').count())
            await check(
              () => click('#jobs details summary'),
              '#jobs details',
              () => show('#jobs details:not([open])'),
              () => show('#jobs details[open]'),
            );
        },
      ],
      [
        '/roblox-opportunities/',
        async ({ check, click, show, change, value }) => {
          await check(
            () => click('#market-tab'),
            '#ideas .card',
            () => show('#ideas-page'),
            () => show('#market-page'),
          );
          await check(
            () => change('#genre'),
            '#genre',
            async () => assert.equal(await value('#genre'), ''),
            async () => assert.ok(await value('#genre')),
          );
        },
      ],
      [
        '/roblox/assets/',
        async ({ check, click, show }) => {
          await check(
            () => click('button[data-view=queue]'),
            '#overview > *',
            () => show('#library-view'),
            () => show('#queue-view'),
          );
        },
      ],
      [
        '/roblox-review/',
        async ({ check, click, show, change, value, p }) => {
          await show('#project:enabled');
          await check(
            () => click('#settings-open'),
            '#settings-open:enabled',
            () => p.locator('#settings').waitFor({ state: 'hidden' }),
            () => show('#settings[open]'),
          );
          await p.goBack();
          await p.locator('#settings').waitFor({ state: 'hidden' });
          if (await p.locator('#compare-open').isVisible()) {
            await check(
              async () => {
                await click('#compare-open');
                await p.waitForFunction(() => location.search.includes('compare='));
              },
              '#compare-open',
              () => p.locator('#comparison').waitFor({ state: 'hidden' }),
              () => show('#comparison[open]'),
              false,
            );
            await p.goBack();
            await p.locator('#comparison').waitFor({ state: 'hidden' });
          }
          await check(
            () => click('#queue-tab'),
            '#queue-tab',
            () => show('#changes'),
            () => show('#jobs'),
          );
          await check(
            () => click('#overview-tab'),
            '#overview-tab',
            () => show('#jobs'),
            () => show('#overview'),
          );
          await click('#changes-tab');
          await show('#project:enabled');
          const old = await value('#project');
          const next = await p.locator('#project').evaluate((e) => (e.selectedIndex + 1) % e.options.length);
          await check(
            async () => {
              await change('#project', next);
              await p.waitForFunction(
                (old) => new URL(location.href).searchParams.get('project') !== old,
                old,
              );
            },
            '#project:enabled',
            async () => {
              await show('#project:enabled');
              assert.equal(await value('#project'), old);
            },
            async () => {
              await show('#project:enabled');
              assert.notEqual(await value('#project'), old);
            },
          );
        },
      ],
      [
        '/atdl/materials',
        async ({ check, show, change, value }) => {
          await check(
            () => change('#material-kind'),
            '#material-kind',
            async () => assert.equal(await value('#material-kind'), 'all'),
            async () => assert.notEqual(await value('#material-kind'), 'all'),
          );
        },
      ],
    ];
    for (let i = 0; i < checks.length; i += 3)
      await Promise.all(checks.slice(i, i + 3).map((a) => test(...a)));
    if (!process.env.ONLY) {
      const p = await createPage('/');
      const tap = async (selector) => p.locator(selector).first().tap();
      const visible = async (selector) => p.locator(selector).first().waitFor({ state: 'visible' });
      await visible('#apps[aria-busy=false]');
      await tap('#reorder');
      await visible('#reorder[aria-pressed=true]');
      const start = p.url();
      const card = p.locator('#apps a.app-card:visible').first();
      const destination = new URL(await card.getAttribute('href'), base);
      await card.tap();
      await p.waitForURL((u) => u.pathname.startsWith(destination.pathname));
      await p.goBack({ waitUntil: 'domcontentloaded' });
      await visible('#reorder[aria-pressed=true]');
      assert.equal(p.url(), start, 'Back from app to Hub Manage');
      await p.goForward({ waitUntil: 'domcontentloaded' });
      assert.ok(new URL(p.url()).pathname.startsWith(destination.pathname));
      await p.close();
      count++;
      console.log('PASS Hub to app and back');
      for (const [route, selector] of [
        ['/manga/#/all?sort=priority&panel=settings', '#settings-dialog[open]'],
        ['/calendar/#/month/2025-11/style', '[data-tab=style][aria-pressed=true]'],
        ['/roblox-opportunities/#/market', '#market-page'],
        ['/roblox-review/#queue', '#jobs'],
        ['/codex/#/compose?panel=projects', '#project-finder[open]'],
        ['/playtests/#/recordings', '#drop[open]'],
        ['/photos/#/folders', 'nav [data-act="page:folders"].current'],
      ]) {
        const t = await createPage(route);
        await t.locator(selector).first().waitFor({ state: 'visible' });
        if (route.startsWith('/calendar/'))
          assert.equal(await t.locator('#monthInput').inputValue(), '2025-11');
        await t.close();
        count++;
        console.log('PASS fresh link', route.split('#')[0]);
      }
    }
    console.log({ count, failures, errors });
    if (failures || errors.length) process.exitCode = 1;
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e.message.slice(0, 250));
  process.exitCode = 1;
});

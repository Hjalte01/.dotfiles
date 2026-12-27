// Only navigation lives here. No cookies, drafts, search text, or replay of
// action buttons. Each adapter owns its route and its finite set of controls.
(() => {
  'use strict';
  if (self !== top) return;
  const one = selector => document.querySelector(selector);
  const all = selector => [...document.querySelectorAll(selector)];
  const byId = id => document.getElementById(id);
  const on = (type, selector, fn) => document.addEventListener(type, event => {
    if (event.target instanceof Element && event.target.closest(selector)) fn(event);
  }, type === 'toggle');
  const pressed = element => element.getAttribute('aria-pressed') === 'true';
  function ready(element, check, start) {
    if (!element) return;
    if (check()) return start();
    const observer = new MutationObserver(() => {
      if (!check()) return;
      observer.disconnect();
      start();
    });
    observer.observe(element, { childList: true, attributes: true });
    addEventListener('pagehide', () => observer.disconnect(), { once: true });
  }
  function select(element, value, event = 'change') {
    if (!element || element.value === value || ![...element.options].some(o => o.value === value)) return;
    element.value = value;
    element.dispatchEvent(new Event(event, { bubbles: true }));
  }
  function route(view, fields = {}) {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(fields)) if (value) params.set(key, value);
    return '#/' + view + (params.size ? '?' + params : '');
  }

  // pushState doesn't fire hashchange. Safari and Chromium can deliver both
  // events on traversal, so apply each destination once, after form restoration.
  function views(read, show, { initial = false, dialogs = {} } = {}) {
    let restoring = false;
    let last = '';
    let pending = 0;
    const entries = Object.entries(dialogs).filter(([id]) => byId(id));
    const current = () => {
      const hash = read();
      const open = currentPanel();
      if (!open) return hash;
      const [, [key, , detail]] = open;
      return hash + (hash.includes('?') ? '&' : '?') + 'panel=' + key +
        (detail ? '&id=' + encodeURIComponent(detail()) : '');
    };
    function replace(hash) {
      history.replaceState(history.state, '', hash);
    }
    function save() {
      if (restoring || pending) return;
      const hash = current();
      if (last === hash) return;
      last = hash;
      if (location.hash === hash) return;
      if (history.state?.hubParent === hash) {
        history.back();
        return;
      }
      const leaving = location.hash.includes('panel=');
      if (leaving && !currentPanel()) {
        replace(hash);
        return;
      }
      const parent = currentPanel() && !leaving ? read() : null;
      history.pushState({ hubParent: parent }, '', hash);
    }
    function currentPanel() {
      return entries.find(([id]) => byId(id).open);
    }
    const base = read();
    function restore() {
      pending = 0;
      const value = location.hash.startsWith('#/') ? location.hash : base;
      const [view, query] = value.slice(2).split('?');
      const fields = new URLSearchParams(query);
      restoring = true;
      try {
        for (const [id, [key]] of entries) {
          if (byId(id).open && fields.get('panel') !== key) byId(id).close();
        }
        show(view, fields);
        for (const [id, [key, open]] of entries) {
          if (fields.get('panel') === key && !byId(id).open) open(fields.get('id'));
        }
        last = current();
        if (value !== last && location.hash.startsWith('#/')) replace(last);
      } finally { restoring = false; }
    }
    function schedule() {
      clearTimeout(pending);
      pending = setTimeout(restore, 0);
    }
    addEventListener('popstate', schedule);
    addEventListener('hashchange', schedule);
    if (location.hash.startsWith('#/')) restore();
    else {
      last = current();
      if (initial && !location.hash) replace(last);
    }
    const observer = new MutationObserver(save);
    for (const [id] of entries) observer.observe(byId(id), { attributes: true, attributeFilter: ['open'] });
    return save;
  }

  function hub() {
    const category = byId('app-category');
    const inactive = byId('inactive-only');
    const manage = byId('reorder');
    const save = views(() => route(pressed(inactive) ? 'inactive' : 'apps', {
      category: category.value, manage: pressed(manage) ? '1' : ''
    }), (view, fields) => {
      if (!inactive.hidden && pressed(inactive) !== (view === 'inactive')) inactive.click();
      if (!manage.hidden && pressed(manage) !== (fields.get('manage') === '1')) manage.click();
      select(category, fields.get('category') || '');
    }, { dialogs: { 'timeout-dialog': ['focus', () => byId('timeouts').click()] } });
    on('change', '#app-category', save);
    on('click', '#inactive-only, #reorder', save);
  }

  function games() {
    // The catalogue rebuilds the whole row on every batch change.
    const save = views(() => {
      const active = one('#batches .active');
      return route('games', { batch: active === one('#batches button') ? '' : active?.textContent });
    }, (_, fields) => {
      const buttons = all('#batches button');
      const wanted = buttons.find(button => button.textContent === fields.get('batch')) || buttons[0];
      if (!wanted.classList.contains('active')) wanted.click();
    });
    byId('batches').addEventListener('click', save);
  }

  function queue() {
    // The existing drawer moves the card's live form into the dialog. Let
    // its close handler return that form (including unsent files) to the card.
    const drawer = byId('item-drawer');
    const finder = one('[data-project-search]');
    if (!drawer) return;
    const panels = {
      'item-drawer': ['run', id => {
        if (!/^\d+$/.test(id)) return;
        const link = byId('run-' + id)?.querySelector('[data-open-item]');
        if (link) link.click();
      }, () => drawerCard?.id.slice(4) || '']
    };
    if (finder) panels['project-finder'] = ['projects', () => finder.click()];
    const composer = one('.queue-compose');
    const filters = one('.queue-filters');
    const save = views(() => route(composer?.open ? 'compose' : 'queue', {
      filters: filters?.open ? '1' : ''
    }), (view, fields) => {
      if (composer) composer.open = view === 'compose';
      if (filters) filters.open = fields.has('filters');
    }, { dialogs: panels });
    on('toggle', '.queue-compose, .queue-filters', save);
  }

  function manga() {
    const status = byId('status-filter');
    const source = byId('source-filter');
    const sorter = byId('sort');
    const save = views(() => route(one('#tabs [aria-pressed=true]').dataset.filter, {
      status: status.value, source: source.value, sort: sorter.value,
      series: all('.series-entry:has(details[open])').map(item => item.dataset.id).join(',')
    }), (view, fields) => {
      const tab = all('#tabs [data-filter]').find(button => button.dataset.filter === view);
      if (tab && !pressed(tab)) tab.click();
      select(status, fields.get('status') || '');
      select(source, fields.get('source') || '');
      select(sorter, fields.get('sort') || sorter.options[0].value);
      const expanded = new Set((fields.get('series') || '').split(','));
      for (const details of all('.series-entry details')) {
        details.open = expanded.has(details.closest('[data-id]').dataset.id);
      }
    }, { initial: true, dialogs: {
      'settings-dialog': ['settings', () => byId('settings').click()],
      'reader-dialog': ['reader', () => byId('reader-setup').click()],
      'log-dialog': ['log', () => byId('paste-log').click()],
      'backup-dialog': ['backup', () => byId('backup').click()],
      editor: ['series', id => {
        if (id === 'new') byId('add').click();
        else all('.series-entry').find(row => row.dataset.id === id)?.querySelector('.series-edit')?.click();
      }, () => editing || 'new']
    } });
    on('click', '#tabs [data-filter]', save);
    on('change', '#status-filter, #source-filter, #sort', save);
    on('toggle', '.series-entry details', save);
  }

  function calendar() {
    // The calendar is a classic script. Read its view state directly, without
    // replaying an arrow key (which would also shift the user's print range).
    const read = () => route(state.viewMode + '/' + monthInput.value + '/' + state.activePanel, {
      drawer: state.imageDrawerOpen ? state.imageDrawerTab : '',
      collapsed: state.controlsCollapsed ? '1' : ''
    });
    const save = views(read, (path, fields) => {
      const [mode, month, panel] = path.split('/');
      if (!['year', 'month'].includes(mode) || !validMonth(month)) return;
      if (!all('[data-tab]').some(el => el.dataset.tab === panel)) return;
      monthInput.value = month;
      state.viewMode = mode;
      state.activePanel = panel;
      state.controlsCollapsed = fields.has('collapsed');
      const drawer = fields.get('drawer');
      state.imageDrawerOpen = ['images', 'extra'].includes(drawer);
      if (state.imageDrawerOpen) state.imageDrawerTab = drawer;
      render();
    }, { initial: true });
    // These controls also change through keyboard navigation and day clicks.
    for (const type of ['click', 'change', 'keydown']) {
      document.addEventListener(type, () => queueMicrotask(save));
    }
  }

  function playtests() {
    const drop = byId('drop');
    const jobs = byId('jobs');
    const guide = one('details.guide');
    function restore() {
      const save = views(() => route(drop.open ? 'recordings' : 'upload', {
        tips: guide?.open ? '1' : '',
        sessions: all('#jobs details[open]').map(el => el.parentNode.id.slice(4)).join(',')
      }), (view, fields) => {
        drop.open = view === 'recordings';
        if (guide) guide.open = fields.has('tips');
        const selected = new Set((fields.get('sessions') || '').split(','));
        for (const panel of all('#jobs details')) panel.open = selected.has(panel.parentNode.id.slice(4));
      });
      on('toggle', '#drop, #jobs details, details.guide', save);
    }
    if (!location.hash.includes('sessions=')) restore();
    else ready(jobs, () => jobs.children.length || !byId('empty').hidden, restore);
  }

  function opportunities() {
    const snapshot = byId('history');
    const genreField = byId('genre');
    const save = views(() => {
      const current = snapshots[Number(snapshot.value)];
      return pressed(byId('market-tab')) ? route('market', {
        snapshot: current?.time, chart: current?.chartId || current?.chart, genre: genreField.value
      }) : route('ideas');
    }, (view, fields) => {
      byId(view === 'market' ? 'market-tab' : 'ideas-tab').click();
      if (view !== 'market') return;
      const index = snapshots.findIndex(s => String(s.time) === fields.get('snapshot') &&
        (s.chartId || s.chart) === fields.get('chart'));
      select(snapshot, String(Math.max(index, 0)));
      select(genreField, fields.get('genre') || '');
    }, { dialogs: { editor: ['idea', id => {
      if (id === 'new') edit(-1);
      else if (/^\d+$/.test(id) && ideas[Number(id) - 1]) edit(Number(id) - 1);
    }, () => editing < 0 ? 'new' : String(editing + 1)] } });
    on('click', '#ideas-tab, #market-tab', save);
    on('change', '#history, #genre', save);
    new MutationObserver(save).observe(snapshot, { childList: true });
  }

  function assets() {
    const filter = byId('filter');
    const category = byId('category');
    const save = views(() => route(state.view, {
      category: category.value, filter: filter.value
    }), (view, fields) => {
      const button = all('button[data-view]').find(b => b.dataset.view === view && !b.hidden);
      (button || one('[data-view="library"]')).click();
      select(category, fields.get('category') || '');
      select(filter, fields.get('filter') || 'review');
    }, { dialogs: {
      'review-dialog': ['asset', id => {
        if (gameItems().some(item => item.id === id)) openReview(id);
      }, () => state.selected]
    } });
    on('click', 'button[data-view]', save);
    on('change', '#filter, #category', save);
    addEventListener('studio-game-change', save);
    on('click', '#next-asset', save);
  }

  function materials() {
    const fields = ['topic', 'kind', 'status'];
    function restore() {
      const params = new URLSearchParams(location.search);
      for (const key of fields) select(byId('material-' + key), params.get(key) || 'all', 'input');
    }
    on('change', '#material-topic, #material-kind, #material-status', () => {
      const url = new URL(location.href);
      for (const key of fields) {
        const value = byId('material-' + key).value;
        if (value === 'all') url.searchParams.delete(key);
        else url.searchParams.set(key, value);
      }
      if (url.href !== location.href) history.pushState(null, '', url);
    });
    addEventListener('popstate', () => setTimeout(restore, 0));
  }

  // Review serves its own live script from the coordinator. Keep its existing
  // #queue, #overview, ?project= and ?compare= links, including old bookmarks.
  function review() {
    if (typeof setView !== 'function' || typeof switchProject !== 'function' ||
        typeof writeComparisonLink !== 'function') return;
    const nativeView = setView;
    const nativeProject = switchProject;
    const run = byId('run');
    const settings = byId('settings');
    const comparisonDialog = byId('comparison');
    const overlay = () => run.open ? 'run' : settings.open ? 'settings' : '';
    function push(url, parent = '') {
      if (url.href !== location.href) history.pushState({ hubParent: parent }, '', url);
    }
    setView = (next, update = true) => {
      nativeView(next, false);
      if (update) {
        const url = new URL(location.href);
        url.hash = next === 'changes' ? '' : next;
        push(url);
      }
    };
    // refresh() normalizes the current address. Keep the prior entry intact
    // when the user explicitly selects a different project.
    switchProject = async project => {
      const previous = new URL(location.href);
      const ok = await nativeProject(project);
      const next = new URL(location.href);
      if (ok && previous.searchParams.get('project') !== next.searchParams.get('project')) {
        history.replaceState(null, '', previous);
        push(next);
      }
      return ok;
    };
    let restoring = false;
    let requested = false;
    async function restore() {
      if (!state || restoring) { requested = true; return; }
      restoring = true;
      try {
        do {
          requested = false;
          const url = new URL(location.href);
          const params = url.searchParams;
          const project = params.get('project');
          if (project && project !== state.project && state.projects.some(p => p.id === project)) {
            await nativeProject(project);
            if (requested) continue;
          }
          nativeView(['#overview', '#queue'].includes(url.hash) ? url.hash.slice(1) : 'changes', false);
          const id = params.get('run');
          if (run.open && !id) run.close();
          if (settings.open && !params.has('settings')) settings.close();
          if (comparisonDialog.open && !params.has('compare')) comparisonDialog.close();
          if (id && /^[a-zA-Z0-9_-]{1,80}$/.test(id) && String(currentJob) !== id) {
            const job = state.jobs?.find(row => String(row.id) === id);
            void openRun(job?.id ?? id);
          }
          else if (params.has('settings') && !settings.open && !run.open) openSettings();
          else if (params.has('compare') && !comparisonDialog.open) {
            const keys = params.get('compare').split(',').map(key => {
              try { return decodeURIComponent(key); } catch { return key; }
            });
            if (keys.length === 2) void openComparison(keys);
          }
        } while (requested);
      } finally { restoring = false; }
    }
    function syncPanel() {
      if (restoring) return;
      const url = new URL(location.href);
      url.searchParams.delete('run');
      url.searchParams.delete('settings');
      const parent = url.href;
      if (overlay() === 'run') url.searchParams.set('run', currentJob);
      if (overlay() === 'settings') url.searchParams.set('settings', '1');
      if (url.href === location.href) return;
      if (!overlay() && history.state?.hubParent === parent) history.back();
      else if (!overlay()) history.replaceState(null, '', url);
      else push(url, parent);
    }
    // A comparison is its own destination. Stepping through the two
    // selectors only updates the existing comparison.
    const nativeComparison = writeComparisonLink;
    writeComparisonLink = keys => {
      const current = new URL(location.href);
      const old = current.searchParams.has('compare');
      if (!old && !keys) return;
      if (keys && !old) {
        const next = new URL(current);
        next.searchParams.set('compare', keys.map(encodeURIComponent).join(','));
        push(next, current.href);
      } else if (keys) {
        const parent = history.state?.hubParent;
        nativeComparison(keys);
        if (parent) history.replaceState({ hubParent: parent }, '', location.href);
      } else {
        current.searchParams.delete('compare');
        if (history.state?.hubParent === current.href) history.back();
        else nativeComparison(null);
      }
    };
    const panels = new MutationObserver(syncPanel);
    for (const dialog of [run, settings]) panels.observe(dialog, { attributes: true, attributeFilter: ['open'] });
    addEventListener('popstate', restore);
    ready(byId('project'), () => Boolean(state), restore);
  }

  const path = location.pathname.replace(/\/index\.html$/, '/').replace(/\/$/, '') || '/';
  switch (path) {
    case '/':
      ready(byId('apps'), () => byId('apps').getAttribute('aria-busy') === 'false', hub);
      break;
    case '/games':
      ready(byId('batches'), () => one('#batches .active'), games);
      break;
    case '/codex': queue(); break;
    case '/calendar':
      ready(byId('app'), () => !byId('app').inert && typeof validMonth === 'function', calendar);
      break;
    case '/manga':
      ready(byId('settings'), () => !byId('settings').disabled, manga);
      break;
    case '/playtests': if (byId('drop')) playtests(); break;
    case '/roblox-opportunities':
      ready(byId('history'), () => byId('history').options.length, opportunities);
      break;
    case '/roblox-review': if (byId('changes-tab')) review(); break;
    case '/roblox/assets':
      ready(byId('overview'), () => byId('overview').children.length, assets);
      break;
    case '/atdl/materials': if (byId('material-topic')) materials(); break;
  }
})();

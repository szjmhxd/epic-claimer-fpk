/*
 * epic-claimer 管理界面脚本（无依赖、无内联事件，符合 CSP script-src 'self'）
 * 兼容根路径 / 与 fnOS 网关前缀 /app/epic-claimer。
 */
(function () {
  'use strict';

  var BASE = (function () {
    var p = location.pathname.replace(/\/index\.html?$/i, '/');
    return p.charAt(p.length - 1) === '/' ? p : p + '/';
  })();

  var REFRESH_MS = 15000;
  var TICK_MS = 20000;

  var TITLES = { free: '免费', history: '历史', notify: '通知', settings: '设置' };

  var ICONS = {
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 1.8"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M8.2 12.4l2.6 2.6 5-5.4"/></svg>',
    checkCircle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.8 2.8L16.2 9"/></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4l8.5 15h-17z"/><path d="M12 10v4.2"/><circle cx="12" cy="17" r="0.4" fill="currentColor"/></svg>',
    minus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M8.5 12h7"/></svg>',
    gift: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="10" width="16" height="10" rx="2"/><path d="M3 7h18v3.5H3z"/><path d="M12 7v13"/><path d="M12 7c-1.6-3.4-5-3.4-5-1.2 0 1.2 1.4 1.2 5 1.2zm0 0c1.6-3.4 5-3.4 5-1.2 0 1.2-1.4 1.2-5 1.2z"/></svg>',
    bell: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9a6 6 0 1 1 12 0c0 5 2 6.5 2 6.5H4S6 14 6 9z"/><path d="M10 19.5a2.1 2.1 0 0 0 4 0"/></svg>',
    refresh: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.4-5.7"/><path d="M20 4.5v3.8h-3.8"/></svg>',
    bolt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M13 3L5.5 13.5H11L10 21l7.5-10.5H12z"/></svg>',
    external: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 4h6v6"/><path d="M20 4l-9 9"/><path d="M18 14v4.5a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 4 18.5v-11A1.5 1.5 0 0 1 5.5 6H10"/></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 11v5"/><circle cx="12" cy="7.8" r="0.4" fill="currentColor"/></svg>'
  };

  var STATUS = {
    pending: { icon: 'clock', cls: 'is-info' },
    claimed: { icon: 'checkCircle', cls: 'is-ok' },
    already_owned: { icon: 'check', cls: 'is-ok' },
    failed: { icon: 'alert', cls: 'is-bad' },
    missed: { icon: 'minus', cls: 'is-muted' },
    unavailable_region: { icon: 'minus', cls: 'is-muted' },
    skipped: { icon: 'minus', cls: 'is-muted' },
    dry_run: { icon: 'clock', cls: 'is-info' },
    upcoming: { icon: 'clock', cls: 'is-info' }
  };

  var RUN_STATUS_TEXT = {
    ok: '已完成',
    all_done: '免费游戏均已领取，无需打开浏览器',
    no_free_games: '当前没有免费游戏',
    api_error: 'Epic 免费游戏接口请求失败',
    browser_unreachable: 'Chrome 浏览器 CDP 不可达',
    not_logged_in: '未登录 Epic 账号',
    security_check: '被 Epic 安全验证拦截',
    check_ok: '检查正常'
  };

  var EVENT_TEXT = {
    claim_success: '领取成功',
    claim_failed: '领取失败',
    login_lost: '登录丢失',
    unreachable: '无法访问',
    heartbeat: '心跳',
    test: '测试通知'
  };

  var TOKEN_KEY = 'epic-claimer.token';
  var HINT_KEY = 'epic-claimer.browser-hint-dismissed';
  var TABS = ['free', 'history', 'notify', 'settings'];

  var state = {
    tab: 'free',
    apiToken: '',
    hostToken: '',
    embedded: false,
    auth: null,
    browserHintDismissed: false,
    testEvent: 'test',
    data: {
      overview: null,
      historyFree: null,
      historyClaimed: null,
      notifications: null,
      logs: null,
      settings: null
    },
    loading: {},
    errors: {},
    historySeg: 'free',
    historyQuery: '',
    settingsDirty: false,
    clock: { epoch: 0, at: 0 },
    runTimer: null,
    toastTimer: null,
    clearArm: 0,
    clearArmKey: ''
  };

  // ----- 小工具 -----
  function $(sel, root) { return (root || document).querySelector(sel); }
  function pad(n) { return (n < 10 ? '0' : '') + n; }

  function el(tag, props) {
    var node = document.createElement(tag);
    var i, k, v;
    if (props) {
      for (k in props) {
        if (!Object.prototype.hasOwnProperty.call(props, k)) continue;
        v = props[k];
        if (v === null || v === undefined || v === false) continue;
        if (k === 'class') node.className = v;
        else if (k === 'text') node.textContent = v;
        else if (k === 'dataset') { for (i in v) { if (Object.prototype.hasOwnProperty.call(v, i)) node.dataset[i] = v[i]; } }
        else if (k.indexOf('on') === 0 && typeof v === 'function') node.addEventListener(k.slice(2).toLowerCase(), v);
        else if (k === 'style') { for (i in v) { if (Object.prototype.hasOwnProperty.call(v, i)) node.style[i] = v[i]; } }
        else if (v === true) node.setAttribute(k, '');
        else node.setAttribute(k, v);
      }
    }
    for (var a = 2; a < arguments.length; a++) {
      var children = Array.isArray(arguments[a]) ? arguments[a] : [arguments[a]];
      children.forEach(function (c) {
        if (c === null || c === undefined || c === false) return;
        node.appendChild(c.nodeType ? c : document.createTextNode(String(c)));
      });
    }
    return node;
  }

  function icon(name) {
    var wrap = document.createElement('span');
    wrap.innerHTML = ICONS[name] || ICONS.info;
    return wrap.firstChild;
  }

  function clear(node) { while (node.firstChild) node.removeChild(node.firstChild); }

  function setChildren(node, children) {
    clear(node);
    (Array.isArray(children) ? children : [children]).forEach(function (c) {
      if (c === null || c === undefined || c === false) return;
      node.appendChild(c.nodeType ? c : document.createTextNode(String(c)));
    });
  }

  function storedToken() {
    try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; }
  }

  function saveToken(tok) {
    state.apiToken = tok || '';
    try {
      if (tok) localStorage.setItem(TOKEN_KEY, tok);
      else localStorage.removeItem(TOKEN_KEY);
    } catch (e) { /* 隐私模式忽略 */ }
  }

  function urlToken() {
    try { return new URLSearchParams(location.search).get('token') || ''; } catch (e) { return ''; }
  }

  function isEmbedded() {
    try { return window.parent !== window; } catch (e) { return true; }
  }

  function standaloneUrl() {
    return location.origin + BASE + (location.hash || '#/' + state.tab);
  }

  function openStandalone() {
    var url = standaloneUrl();
    var w = window.open(url, '_blank', 'noopener');
    if (!w) toast('浏览器拦截了新窗口：请允许本站弹出窗口，或手动复制地址在新标签页打开', 'bad', 6000);
  }

  function api(path, options) {
    var opts = Object.assign({ method: 'GET', headers: { 'Accept': 'application/json' } }, options || {});
    if (state.apiToken) opts.headers = Object.assign({ 'X-Epic-Token': state.apiToken }, opts.headers);
    if (opts.body !== undefined && typeof opts.body !== 'string') {
      opts.body = JSON.stringify(opts.body);
      opts.headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers);
    }
    return fetch(BASE + 'api/' + path, opts).then(function (res) {
      return res.json().catch(function () { return { ok: false, message: '服务器返回异常（HTTP ' + res.status + '）' }; })
        .then(function (body) {
          if (!res.ok || !body || body.ok === false) {
            var msg = (body && (body.message || body.error)) || ('请求失败（HTTP ' + res.status + '）');
            var err = new Error(msg);
            err.status = res.status;
            err.body = body || {};
            throw err;
          }
          return body;
        });
    });
  }

  // ----- 时间 -----
  function syncClock(o) {
    if (o && typeof o.now_epoch === 'number') {
      state.clock.epoch = o.now_epoch;
      state.clock.at = Date.now();
    }
  }

  function nowEpoch() {
    if (!state.clock.at) return Date.now() / 1000;
    return state.clock.epoch + (Date.now() - state.clock.at) / 1000;
  }

  function parseIso(iso) {
    if (!iso) return null;
    var d = new Date(iso);
    return isNaN(d.getTime()) ? null : d;
  }

  function fmtClock(d) { return pad(d.getHours()) + ':' + pad(d.getMinutes()); }

  function fmtShort(d) {
    if (!d) return '';
    var now = new Date();
    var s = pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + fmtClock(d);
    return d.getFullYear() !== now.getFullYear() ? d.getFullYear() + '-' + s : s;
  }

  function fmtDateTime(iso) {
    var d = parseIso(iso);
    if (!d) return iso ? String(iso) : '—';
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate()) + ' ' + fmtClock(d);
  }

  function fmtNice(iso) {
    var d = parseIso(iso);
    if (!d) return iso ? String(iso) : '—';
    return d.getFullYear() === new Date().getFullYear() ? fmtShort(d) : fmtDateTime(iso);
  }

  function fmtDur(sec) {
    sec = Math.max(0, Math.floor(sec));
    if (sec < 60) return '不到 1 分钟';
    var m = Math.floor(sec / 60);
    if (m < 60) return m + ' 分钟';
    var h = Math.floor(m / 60), mm = m % 60;
    if (h < 24) return mm ? h + ' 小时 ' + mm + ' 分' : h + ' 小时';
    var d = Math.floor(h / 24), hh = h % 24;
    return hh ? d + ' 天 ' + hh + ' 小时' : d + ' 天';
  }

  function dayDiff(epoch, ref) {
    var a = new Date(epoch * 1000), b = new Date(ref * 1000);
    var da = new Date(a.getFullYear(), a.getMonth(), a.getDate()).getTime();
    var db = new Date(b.getFullYear(), b.getMonth(), b.getDate()).getTime();
    return Math.round((da - db) / 86400000);
  }

  function whenText(epoch) {
    if (!epoch) return '未安排';
    var now = nowEpoch();
    var diff = epoch - now;
    var d = new Date(epoch * 1000);
    var hhmm = fmtClock(d);
    var label;
    if (diff <= 0) return '即将开始';
    var dd = dayDiff(epoch, now);
    if (dd === 0) label = '今天 ' + hhmm;
    else if (dd === 1) label = '明天 ' + hhmm;
    else label = fmtShort(d);
    return label + '（' + fmtDur(diff) + '后）';
  }

  function fmtRange(startIso, endIso) {
    var a = parseIso(startIso), b = parseIso(endIso);
    if (!a && !b) return '时间未知';
    return (a ? fmtShort(a) : '?') + ' 至 ' + (b ? fmtShort(b) : '?');
  }

  function maskUrl(url) {
    if (!url) return '';
    return String(url).replace(/^(https?:\/\/[^\/]+).*$/, '$1/…');
  }

  // ----- Toast -----
  function toast(message, kind, ms) {
    var box = $('#toast');
    if (!box) return;
    if (state.toastTimer) clearTimeout(state.toastTimer);
    clear(box);
    box.className = 'toast is-' + (kind || 'info');
    box.appendChild(icon(kind === 'bad' ? 'alert' : (kind === 'ok' ? 'checkCircle' : 'info')));
    box.appendChild(el('span', { text: message }));
    box.hidden = false;
    state.toastTimer = setTimeout(function () { box.hidden = true; }, ms || 4500);
  }

  // ----- 路由 -----
  function tabFromHash() {
    var m = /^#\/([a-z]+)/.exec(location.hash || '');
    return m && TABS.indexOf(m[1]) >= 0 ? m[1] : 'free';
  }

  function switchTab(tab, keepHash) {
    if (TABS.indexOf(tab) < 0) tab = 'free';
    state.tab = tab;
    if (!keepHash && tabFromHash() !== tab) {
      try { history.replaceState(null, '', location.pathname + location.search + '#/' + tab); }
      catch (e) { location.hash = '#/' + tab; }
    }
    state.settingsDirty = false;
    renderShell();
    loadTab(tab, false);
  }

  // ----- 加载 -----
  function needEndpoints(tab) {
    if (tab === 'free') return ['overview'];
    if (tab === 'history') return ['historyFree', 'historyClaimed'];
    if (tab === 'notify') return ['notifications', 'logs'];
    if (tab === 'settings') return ['settings'];
    return [];
  }

  function fetchEndpoint(name) {
    if (name === 'overview') return api('overview');
    if (name === 'historyFree') return api('history/free');
    if (name === 'historyClaimed') return api('history/claimed');
    if (name === 'notifications') return api('notifications');
    if (name === 'logs') return api('logs?lines=80');
    if (name === 'settings') return api('settings');
    return Promise.reject(new Error('未知接口'));
  }

  function loadTab(tab, silent) {
    var names = needEndpoints(tab);
    if (!silent) {
      state.loading[tab] = true;
      state.errors[tab] = '';
      if (state.tab === tab) renderView();
    }
    return Promise.all(names.map(function (name) {
      return fetchEndpoint(name).then(function (data) {
        state.data[name] = data;
        if (name === 'overview') syncClock(data);
        if (name === 'settings') state.settingsDirty = false;
        state.errors[tab] = '';
      }).catch(function (err) {
        if (!silent || !state.data[name]) state.errors[tab] = err.message || '加载失败';
      });
    })).then(function () {
      state.loading[tab] = false;
      if (state.tab === tab) {
        if (tab === 'settings') renderSettingsFromData();
        else renderView();
        renderShell();
      }
    });
  }

  // ----- 外壳（导航 / 标题 / 工具栏） -----
  function renderShell() {
    var tab = state.tab;
    Array.prototype.forEach.call(document.querySelectorAll('[data-tab]'), function (btn) {
      if (btn.dataset.tab === tab) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    });
    document.title = TITLES[tab] + ' · Epic 免费游戏领取';
    $('#page-title').textContent = TITLES[tab];

    var sub = '';
    var o = state.data.overview;
    if (tab === 'free' && o) sub = '每 15 秒自动刷新';
    else if (tab === 'history') {
      var hf = state.data.historyFree, hc = state.data.historyClaimed;
      var parts = [];
      if (hf) parts.push('免费记录 ' + hf.total + ' 条');
      if (hc) parts.push('领取记录 ' + hc.total + ' 条');
      sub = parts.join(' · ');
    } else if (tab === 'notify') sub = 'Webhook Hub 通知与运行日志';
    else if (tab === 'settings') sub = '修改后立即写入配置并生效';
    $('#page-sub').textContent = sub;

    // 侧边栏底部：定时任务摘要
    var foot = $('#sidebar-foot');
    clear(foot);
    if (o) {
      var sch = o.schedule || {};
      foot.appendChild(el('strong', { text: '下次自动检查' }));
      foot.appendChild(el('span', { text: whenText(sch.next_run_at) }));
      if (o.config && o.config.run_times) foot.appendChild(el('span', { text: ' · 每日 ' + o.config.run_times.join('、') }));
      foot.appendChild(el('div', { class: 'mode-note' }, icon(state.hostToken ? 'checkCircle' : 'external'),
        el('span', { text: state.hostToken ? '飞牛 Web 弹窗 · 已获取宿主凭证' : '独立窗口 / 浏览器访问' })));
    } else {
      foot.appendChild(el('span', { text: '正在读取计划…' }));
    }

    // 工具栏：任何页签都可以「独立窗口打开」（新标签页直接打开同一个飞牛网关地址）
    var actions = $('#toolbar-actions');
    clear(actions);
    actions.appendChild(el('button', {
      type: 'button', class: 'btn btn--tinted btn--compact',
      title: state.embedded ? '在新标签页中独立打开（飞牛登录态自动复用）' : '在新标签页中重新打开本页面',
      'aria-label': '独立窗口打开', onclick: openStandalone
    }, icon('external'), el('span', { class: 'btn-label', text: '独立窗口' })));
    if (tab === 'free') {
      var busy = o && o.daemon && (o.daemon.run_state === 'running' || o.daemon.run_state === 'queued');
      var preview = o && o.daemon && o.daemon.active === false;
      var btn = el('button', {
        type: 'button', class: 'btn btn--prominent btn--compact', disabled: busy || preview || !o,
        title: preview ? '界面预览模式（--web）没有运行领取守护进程' : '',
        onclick: runNow
      }, busy ? el('span', { class: 'spinner' }) : icon('bolt'), busy ? (o.daemon.run_state === 'running' ? '领取中…' : '排队中…') : '立即领取');
      actions.appendChild(btn);
    } else if (tab === 'history') {
      actions.appendChild(el('button', { type: 'button', class: 'btn btn--tinted btn--compact', onclick: function () { loadTab('history', false); } }, icon('refresh'), '刷新'));
    } else if (tab === 'notify') {
      actions.appendChild(el('button', { type: 'button', class: 'btn btn--tinted btn--compact', onclick: function () { loadTab('notify', false); } }, icon('refresh'), '刷新'));
    }

    var brand = $('#brand-version');
    if (brand && o && o.app && o.app.version) brand.textContent = '领取助手 v' + o.app.version;
  }

  function renderView() {
    var view = $('#view');
    var tab = state.tab;
    var err = state.errors[tab];
    if (state.loading[tab] && !state.data[needEndpoints(tab)[0]] && !err) {
      setChildren(view, skeletonFor(tab));
      return;
    }
    if (err && !state.data[needEndpoints(tab)[0]]) {
      setChildren(view, [errorBlock(err, function () { loadTab(tab, false); })]);
      return;
    }
    if (tab === 'free') renderFree();
    else if (tab === 'history') renderHistory();
    else if (tab === 'notify') renderNotify();
    else if (tab === 'settings') {
      if (state.settingsDirty) return; // 用户正在编辑，不覆盖表单
      renderSettingsFromData();
    }
  }

  function skeletonFor(tab) {
    var out = [];
    for (var i = 0; i < (tab === 'free' ? 2 : 3); i++) {
      out.push(el('div', { class: 'skeleton skeleton--card', style: { height: tab === 'free' ? '320px' : '160px' } }));
    }
    return out;
  }

  function errorBlock(message, onRetry) {
    return el('div', { class: 'empty' },
      el('span', {}, icon('alert')),
      el('span', { class: 'empty-title', text: '加载失败' }),
      el('span', { class: 't-footnote', text: message }),
      el('button', { type: 'button', class: 'btn btn--tinted', onclick: onRetry }, '重试')
    );
  }

  // ----- 免费页 -----
  function renderFree() {
    var view = $('#view');
    var o = state.data.overview;
    if (!o) { renderView(); return; }
    syncClock(o);
    var out = [];
    var c = o.counts || {};

    // 概览卡
    var headline;
    if (!c.current) headline = '现在没有限免游戏';
    else if (c.pending > 0) headline = c.current + ' 个限免，' + c.pending + ' 个待领取';
    else if (c.failed > 0) headline = c.current + ' 个限免，' + c.failed + ' 个领取失败待重试';
    else headline = c.current + ' 个限免都已领取';
    var sch = o.schedule || {};
    var card = el('section', { class: 'card summary-card' },
      el('p', { class: 't-footnote t-secondary', text: '当前状态' }),
      el('p', { class: 't-title-3 summary-headline', text: headline }),
      el('div', { class: 'summary-line' }, icon('clock'), el('span', { text: '下次自动检查：' + whenText(sch.next_run_at) })),
      o.config && o.config.run_times ? el('div', { class: 'summary-line' }, icon('refresh'), el('span', { text: '每日 ' + o.config.run_times.join('、') + ' · 失败重试间隔 ' + o.config.retry_cooldown_min + ' 分钟' })) : null
    );
    if (sch.next_retry_at) {
      card.appendChild(el('div', { class: 'summary-line' }, icon('alert'), el('span', { text: '下一次失败重试：' + whenText(sch.next_retry_at) })));
    }
    if (o.manual && o.manual.time) {
      card.appendChild(el('div', { class: 'summary-line' }, icon(o.manual.ok ? 'checkCircle' : 'alert'),
        el('span', { text: '上次手动触发：' + fmtDateTime(o.manual.time) + ' · ' + (o.manual.status || '') + (o.manual.dry_run ? '（试运行）' : '') })));
    }
    if (o.daemon && o.daemon.run_state && o.daemon.run_state !== 'idle') {
      card.appendChild(el('div', { class: 'summary-line' }, el('span', { class: 'spinner' }),
        el('span', { text: o.daemon.run_state === 'running' ? '正在检查并领取，页面会自动刷新结果…' : '已排队，马上开始领取…' })));
    }
    if (o.daemon && o.daemon.active === false) {
      card.appendChild(el('div', { class: 'notice' }, icon('info'), el('span', { text: '当前是界面预览模式（--web），没有运行领取守护进程，无法「立即领取」，也不会定时执行。' })));
    }
    if (o.config && !o.config.webhook_configured) {
      card.appendChild(el('div', { class: 'notice' }, icon('info'), el('span', { text: '尚未配置 Webhook 通知地址，领取失败时只会写本地日志，不会推送提醒。可到「设置」填写。' })));
    }
    if (o.offers_source && o.offers_source !== 'live') {
      var why = o.offers_source === 'cache' ? '实时获取失败，显示的是缓存数据' + (o.offers_error ? '（' + o.offers_error + '）' : '') : '实时获取失败，显示的是上次运行缓存的数据';
      card.appendChild(el('div', { class: 'notice' }, icon('alert'), el('span', { text: '免费列表' + why })));
    }
    out.push(card);

    // 当前限免
    out.push(el('h2', { class: 'list-section-header', text: '当前限免（' + (o.current || []).length + '）' }));
    if (!o.current || !o.current.length) {
      out.push(el('div', { class: 'empty' }, icon('gift'),
        el('span', { class: 'empty-title', text: '当前没有限免游戏' }),
        el('span', { class: 't-footnote', text: 'Epic 每周四晚更新免费游戏；下次自动检查会自动发现新的限免并尝试领取。' })));
    } else {
      o.current.forEach(function (g) { out.push(gameCard(g)); });
    }

    // 即将免费
    if (o.upcoming && o.upcoming.length) {
      out.push(el('h2', { class: 'list-section-header', text: '即将免费（' + o.upcoming.length + '）' }));
      out.push(el('div', { class: 'list' }, o.upcoming.map(function (g) { return historyRow(g, 'upcoming'); })));
    }

    setChildren(view, out);
  }

  function gameCard(g) {
    var now = nowEpoch();
    var st = STATUS[g.status] || STATUS.pending;
    var remaining = g.end_epoch ? g.end_epoch - now : (g.remaining_seconds || 0);
    var statusText = g.status_text || g.status;
    if ((g.status === 'pending' || g.status === 'failed') && remaining <= 0) {
      statusText = '已错过';
      st = STATUS.missed;
    }

    var cover = el('div', { class: 'game-cover' + (g.image ? '' : ' no-img') },
      el('span', { class: 'cover-initial', 'aria-hidden': 'true', text: (g.title || '?').slice(0, 1) }),
      g.image ? el('img', {
        src: g.image, alt: '', loading: 'lazy', decoding: 'async',
        onerror: function (e) { e.target.parentNode.classList.add('no-img'); }
      }) : null,
      el('span', { class: 'status-pill' }, icon(st.icon), el('span', { text: statusText }))
    );

    var timeLine = el('p', { class: 'game-meta' }, icon('clock'),
      el('span', { text: '限免 ' + fmtRange(g.start, g.end) + (remaining > 0 ? ' · 还剩 ' + fmtDur(remaining) : ' · 已结束') }));

    var statusLines = [];
    if (g.reason && (g.status === 'failed' || g.status === 'unavailable_region')) {
      statusLines.push(el('small', { text: '原因：' + g.reason + (g.detail ? '（' + g.detail + '）' : '') }));
    } else if (g.status === 'claimed') {
      statusLines.push(el('small', { text: '已由本软件领取' + (g.updated_at ? '，更新于 ' + fmtDateTime(g.updated_at) : '') }));
    } else if (g.status === 'already_owned') {
      statusLines.push(el('small', { text: '账号里已有这款游戏，无需再领' + (g.updated_at ? '（' + fmtDateTime(g.updated_at) + ' 确认）' : '') }));
    } else if (g.status === 'pending') {
      statusLines.push(el('small', { text: '还没领取，会在下一次自动检查或点击「立即领取」时尝试' }));
    } else if (g.status === 'unavailable_region') {
      statusLines.push(el('small', { text: '当前商店区域（' + ((state.data.overview && state.data.overview.config && state.data.overview.config.country) || 'CN') + '）无法领取该游戏' }));
    }

    var progressPct = 0;
    if (g.start_epoch && g.end_epoch && g.end_epoch > g.start_epoch) {
      progressPct = Math.max(0, Math.min(100, Math.round((now - g.start_epoch) / (g.end_epoch - g.start_epoch) * 100)));
    }
    var bar = el('div', { class: 'progress', role: 'img', 'aria-label': '免费期已过 ' + progressPct + '%' },
      el('span', { style: { width: progressPct + '%' } }));

    var desc = (g.description || '').trim();
    var hasDesc = desc && desc.toLowerCase() !== (g.title || '').trim().toLowerCase();
    var body = el('div', { class: 'game-body' },
      el('h2', { class: 't-title-3', text: g.title || '未命名游戏' }),
      timeLine,
      hasDesc ? el('p', { class: 'game-desc', text: desc }) : null,
      el('div', { class: 'game-status ' + st.cls }, icon(st.icon),
        el('span', { class: 'status-text' },
          el('span', { class: 't-headline', text: statusText }),
          statusLines
        )),
      g.start_epoch && g.end_epoch ? bar : null,
      el('div', { class: 'game-foot' },
        el('span', { class: 't-caption-1', text: g.claimed_by_app ? '本次领取来源：本应用' : (g.status === 'claimed' || g.status === 'already_owned' ? '状态来源：本地领取记录' : '状态来源：等待领取') }),
        el('a', { class: 'btn btn--plain btn--compact', href: g.store_url || 'https://store.epicgames.com/zh-CN/free-games', target: '_blank', rel: 'noopener noreferrer' }, '在 Epic 查看', icon('external'))
      )
    );

    return el('article', { class: 'game-card', dataset: { offer: g.offer_id || '' } }, cover, body);
  }

  function historyRow(g, mode) {
    var now = nowEpoch();
    var st = STATUS[g.status] || STATUS.pending;
    var statusText = g.status_text || g.status;
    if (mode === 'free' && g.status === 'upcoming') {
      var startsIn = g.start_epoch ? g.start_epoch - now : (g.starts_in_seconds || 0);
      return el('div', { class: 'list-row' },
        thumb(g),
        el('div', { class: 'row-main' },
          el('span', { class: 'row-title', text: g.title || '未命名游戏' }),
          el('span', { class: 'row-sub', text: (g.start_epoch ? fmtShort(new Date(g.start_epoch * 1000)) + ' 起免费' + (startsIn > 0 ? ' · ' + fmtDur(startsIn) + '后' : '') : '开始时间未知') + (g.end_epoch ? '，至 ' + fmtShort(new Date(g.end_epoch * 1000)) : '') })
        ),
        el('div', { class: 'row-end' }, el('span', { class: 'tag ' + st.cls }, icon(st.icon), el('span', { text: statusText })))
      );
    }
    if ((g.status === 'pending' || g.status === 'failed') && g.end_epoch && g.end_epoch < now) {
      statusText = '已错过';
      st = STATUS.missed;
    }
    var subParts = [fmtRange(g.start, g.end)];
    if (g.reason && (g.status === 'failed' || g.status === 'unavailable_region')) subParts.push('原因：' + g.reason);
    return el('div', { class: 'list-row' },
      thumb(g),
      el('div', { class: 'row-main' },
        el('span', { class: 'row-title', text: g.title || '未命名游戏' }),
        el('span', { class: 'row-sub', text: subParts.join(' · ') })
      ),
      el('div', { class: 'row-end' }, el('span', { class: 'tag ' + st.cls }, icon(st.icon), el('span', { text: statusText })))
    );
  }

  function thumb(g) {
    var initial = (g.title || '?').slice(0, 1);
    if (g.image) {
      return el('span', { class: 'thumb', 'aria-hidden': 'true' },
        el('img', {
          src: g.image, alt: '', loading: 'lazy', decoding: 'async',
          onerror: function (e) {
            var p = e.target.parentNode;
            e.target.remove();
            if (p) p.textContent = initial;
          }
        }));
    }
    return el('span', { class: 'thumb', 'aria-hidden': 'true', text: initial });
  }

  // ----- 历史页 -----
  function renderHistory() {
    var view = $('#view');
    var hf = state.data.historyFree, hc = state.data.historyClaimed;
    if (!hf && !hc) { renderView(); return; }
    var out = [];

    var seg = el('div', { class: 'segmented', role: 'group', 'aria-label': '历史类型' },
      el('button', { type: 'button', 'aria-pressed': state.historySeg === 'free' ? 'true' : 'false', onclick: function () { state.historySeg = 'free'; renderHistory(); } }, '免费记录 (' + (hf ? hf.total : 0) + ')'),
      el('button', { type: 'button', 'aria-pressed': state.historySeg === 'claimed' ? 'true' : 'false', onclick: function () { state.historySeg = 'claimed'; renderHistory(); } }, '领取记录 (' + (hc ? hc.total : 0) + ')')
    );
    out.push(seg);

    if (state.historySeg === 'free') {
      var search = el('input', {
        class: 'field', type: 'search', placeholder: '筛选游戏名称', 'aria-label': '筛选历史免费游戏',
        value: state.historyQuery,
        oninput: function (e) { state.historyQuery = e.target.value; renderHistoryList(); }
      });
      out.push(el('div', { style: { marginBottom: 'var(--space-4)' } }, search));
      out.push(el('div', { id: 'history-list' }));
    } else {
      out.push(el('div', { id: 'history-list' }));
    }
    setChildren(view, out);
    renderHistoryList();
  }

  function renderHistoryList() {
    var box = $('#history-list');
    if (!box) return;
    clear(box);
    if (state.historySeg === 'free') {
      var hf = state.data.historyFree;
      var items = (hf && hf.items) || [];
      var q = state.historyQuery.trim().toLowerCase();
      if (q) items = items.filter(function (it) { return (it.title || '').toLowerCase().indexOf(q) >= 0; });
      if (!hf || !hf.total) {
        box.appendChild(el('div', { class: 'empty' }, icon('clock'),
          el('span', { class: 'empty-title', text: '还没有历史免费记录' }),
          el('span', { class: 't-footnote', text: '每次自动检查或手动领取都会把当时看到的限免与即将免费游戏记到这里，之后可随时回看往期免费游戏。' })));
        return;
      }
      if (!items.length) {
        box.appendChild(el('div', { class: 'empty' }, icon('clock'),
          el('span', { class: 'empty-title', text: '没有匹配的游戏' }),
          el('span', { class: 't-footnote', text: '换个关键词试试' })));
        return;
      }
      box.appendChild(el('div', { class: 'list' }, items.map(function (g) { return historyRow(g, 'free'); })));
      if (hf.total > items.length) {
        box.appendChild(el('p', { class: 'form-hint', text: '按结束时间倒序显示最近 ' + items.length + ' 条（共 ' + hf.total + ' 条）' }));
      }
    } else {
      var hc = state.data.historyClaimed;
      var rows = (hc && hc.items) || [];
      if (!rows.length) {
        box.appendChild(el('div', { class: 'empty' }, icon('gift'),
          el('span', { class: 'empty-title', text: '还没有用本软件领取过游戏' }),
          el('span', { class: 't-footnote', text: '成功领取或确认已在库的游戏会按领取时间倒序显示在这里。' })));
        return;
      }
      box.appendChild(el('div', { class: 'list' }, rows.map(function (h) {
        var isNew = h.status === 'claimed';
        return el('div', { class: 'list-row' },
          thumb(h),
          el('div', { class: 'row-main' },
            el('span', { class: 'row-title', text: h.title || '未命名游戏' }),
            el('span', { class: 'row-sub', text: '领取于 ' + fmtNice(h.time) + (h.promo_end ? ' · 当期限免至 ' + fmtNice(h.promo_end) : '') })
          ),
          el('div', { class: 'row-end' },
            el('span', { class: 'tag ' + (isNew ? 'is-ok' : 'is-muted') }, icon(isNew ? 'checkCircle' : 'check'), el('span', { text: h.status_text || (isNew ? '新领取' : '当时已在库') })))
        );
      })));
      box.appendChild(el('p', { class: 'form-hint', text: '仅统计由本应用领取或确认已在库的游戏（共 ' + rows.length + ' 条）。' }));
    }
  }

  // ----- 通知页 -----
  function renderNotify() {
    var view = $('#view');
    var n = state.data.notifications;
    var logs = state.data.logs;
    if (!n) { renderView(); return; }
    var out = [];

    // 通知渠道与事件
    out.push(el('h2', { class: 'list-section-header', text: '通知渠道与事件' }));
    var evRows = (n.events || []).map(function (ev) {
      var tags = [
        el('span', { class: 'tag ' + (ev.enabled ? 'is-ok' : 'is-muted') }, icon(ev.enabled ? 'checkCircle' : 'minus'),
          el('span', { text: '统一 ' + (ev.enabled ? '开' : '关') }))
      ];
      if (ev.event === 'login_lost' || ev.event === 'unreachable') {
        tags.push(el('span', { class: 'tag ' + (ev.special ? 'is-ok' : 'is-muted') }, icon(ev.special ? 'checkCircle' : 'minus'),
          el('span', { text: '特殊 ' + (ev.special ? '开' : '关') })));
      }
      return el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: ev.label }), el('small', { text: ev.desc || '' })),
        el('div', { class: 'test-row' }, tags));
    });
    var hb = n.heartbeat || {};
    var hbTag = hb.enabled
      ? el('span', { class: 'tag is-ok' }, icon('checkCircle'), el('span', { text: '每 ' + hb.interval_min + ' 分钟' }))
      : el('span', { class: 'tag is-muted' }, icon('minus'), el('span', { text: '关闭' }));
    var hbSub = hb.last_ok
      ? '上次成功 ' + fmtDateTime(hb.last_ok) + (hb.next_at ? ' · 下次 ' + fmtNice(hb.next_at) : '') + ' · 累计 ' + (hb.count || 0) + ' 次'
      : (hb.configured ? '尚未发送过心跳，需配置统一渠道 URL' : '未开启');
    if (hb.last_error) hbSub += ' · ' + hb.last_error;
    var channelRows = [
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '统一通知渠道' }), el('small', { text: n.webhook_configured ? n.webhook_masked : '未配置（Webhook Hub 主会话接收 URL）' })),
        n.webhook_configured ? el('span', { class: 'tag is-ok' }, icon('checkCircle'), el('span', { text: '已配置' }))
          : el('span', { class: 'tag is-bad' }, icon('alert'), el('span', { text: '未配置' }))),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '特殊告警渠道' }), el('small', { text: n.webhook_special_configured ? n.webhook_special_masked : '可选：给登录丢失 / 无法访问单独加一个渠道' })),
        n.webhook_special_configured ? el('span', { class: 'tag is-ok' }, icon('checkCircle'), el('span', { text: '已配置' }))
          : el('span', { class: 'tag is-muted' }, icon('minus'), el('span', { text: '未配置' }))),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '相同事件的通知冷却' }), el('small', { text: '冷却期内同一事件不重复推送，但会记入下方记录' })),
        el('span', { class: 'static-value', text: n.notify_cooldown_hours ? n.notify_cooldown_hours + ' 小时' : '不限制' })),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '心跳（失联监测）' }), el('small', { text: hbSub })),
        hbTag)
    ];
    out.push(el('div', { class: 'list' }, channelRows, evRows));

    // 测试与设置入口
    var testSel = el('select', { class: 'field', id: 'test-event', 'aria-label': '选择要测试的通知类型' },
      el('option', { value: 'test' }, '通用测试通知'),
      el('option', { value: 'claim_success' }, '领取成功'),
      el('option', { value: 'claim_failed' }, '领取失败'),
      el('option', { value: 'login_lost' }, '登录丢失（会同时测特殊渠道）'),
      el('option', { value: 'unreachable' }, '无法访问（会同时测特殊渠道）'),
      el('option', { value: 'heartbeat' }, '心跳'));
    testSel.value = state.testEvent;
    testSel.addEventListener('change', function () { state.testEvent = testSel.value; });
    var testBtn = el('button', { type: 'button', class: 'btn btn--tinted', onclick: function () { sendTestWebhook(testBtn); } }, icon('bell'), '发送测试');
    var card = el('section', { class: 'card' },
      el('div', { class: 'test-row' }, testSel, testBtn),
      el('p', { class: 'form-hint', text: '测试消息会真正发到 Webhook Hub，用来确认渠道与路由规则可用；选择「登录丢失 / 无法访问」时会同时发往特殊渠道（如已配置）。' }),
      el('div', { style: { height: 'var(--space-3)' } }),
      el('button', { type: 'button', class: 'btn btn--plain btn--block', onclick: function () { switchTab('settings'); } }, '修改通知设置')
    );
    out.push(card);

    // 上次运行
    out.push(el('h2', { class: 'list-section-header', text: '上次运行' }));
    var lr = n.last_run || {};
    if (!lr.time) {
      out.push(el('div', { class: 'card' }, el('p', { class: 't-subhead t-secondary', text: '还没有运行记录，守护进程完成第一次检查后会显示在这里。' })));
    } else {
      var lrStatus = lr.status || '';
      var isBad = lrStatus === 'api_error' || lrStatus === 'browser_unreachable' || lrStatus === 'not_logged_in' || lrStatus === 'security_check' || (lr.failures || 0) > 0;
      var lrCard = el('section', { class: 'card' },
        el('div', { class: 'game-status ' + (isBad ? 'is-bad' : 'is-ok') }, icon(isBad ? 'alert' : 'checkCircle'),
          el('span', { class: 'status-text' },
            el('span', { class: 't-headline', text: RUN_STATUS_TEXT[lrStatus] || lrStatus || '未知状态' }),
            el('small', { text: fmtDateTime(lr.time) + (lr.trigger_text ? ' · ' + lr.trigger_text : '') + (lr.duration_s !== null && lr.duration_s !== undefined ? ' · 耗时 ' + lr.duration_s + ' 秒' : '') })
          ))
      );
      if (lr.error) lrCard.appendChild(el('p', { class: 't-footnote t-bad', text: lr.error }));
      if (lr.results && lr.results.length) {
        var rows = lr.results.map(function (r) {
          var st = STATUS[r.status] || STATUS.pending;
          return el('div', { class: 'result-row' },
            el('div', { class: 'row-main' },
              el('span', { class: 'row-title', text: r.title || '未命名游戏' }),
              (r.reason ? el('span', { class: 'row-sub', text: r.reason + (r.detail ? '：' + r.detail : '') }) : null)
            ),
            el('span', { class: 'tag ' + st.cls }, icon(st.icon), el('span', { text: r.status_text || r.status }))
          );
        });
        lrCard.appendChild(el('div', { class: 'list', style: { marginBottom: '0' } }, rows));
      }
      if (lr.failures > 0) {
        lrCard.appendChild(el('div', { class: 'notice' }, icon('bell'),
          el('span', { text: n.webhook_configured ? '本次有 ' + lr.failures + ' 个失败项，已尝试发送失败通知，结果见下方「通知记录」。' : '本次有 ' + lr.failures + ' 个失败项，但尚未配置 Webhook 地址，没有发送通知。' })));
      }
      out.push(lrCard);
    }

    // 通知记录
    out.push(el('h2', { class: 'list-section-header', text: '通知记录（最近 ' + (n.recent || []).length + ' 条）' }));
    if (!n.recent || !n.recent.length) {
      out.push(el('div', { class: 'card' }, el('p', { class: 't-subhead t-secondary', text: '还没有通知记录。发生领取失败、点击「发送测试通知」后会记录在这里。' })));
    } else {
      out.push(el('div', { class: 'list' }, n.recent.map(function (r) {
        var ev = r.event || '';
        var isAlert = ev === 'claim_failed' || ev === 'login_lost' || ev === 'unreachable';
        var evText = EVENT_TEXT[ev] || ev || '通知';
        var chan = r.channel && r.channel !== '统一' ? ' · ' + r.channel + '渠道' : '';
        return el('div', { class: 'result-row' },
          el('div', { class: 'row-main' },
            el('span', { class: 'row-title', text: evText + chan + ' · ' + (r.ok ? '已推送' : '未推送') }),
            el('span', { class: 'row-sub', text: (r.message || '').slice(0, 120) }),
            el('span', { class: 'row-sub', text: fmtDateTime(r.time) + (r.note ? ' · ' + r.note : '') })
          ),
          el('span', { class: 'tag ' + (r.ok ? 'is-ok' : (isAlert ? 'is-bad' : 'is-muted')) },
            icon(r.ok ? 'checkCircle' : (isAlert ? 'alert' : 'minus')),
            el('span', { text: r.ok ? '已发送' : (r.note && r.note.indexOf('冷却') >= 0 ? '冷却中' : '未发送') }))
        );
      })));
    }

    // 运行日志
    out.push(el('h2', { class: 'list-section-header', text: '运行日志' }));
    if (!logs || !logs.lines || !logs.lines.length) {
      out.push(el('div', { class: 'card' },
        el('p', { class: 't-subhead t-secondary', text: logs && logs.exists === false ? '日志文件还未生成，守护进程运行后会出现。' : '暂时没有日志内容。' }),
        logs ? el('p', { class: 'form-hint', text: logs.path }) : null));
    } else {
      out.push(el('pre', { class: 'log-block', tabindex: '0', 'aria-label': '最近 80 行运行日志', text: logs.lines.join('\n') }));
      out.push(el('p', { class: 'form-hint', text: '显示最近 ' + logs.lines.length + ' 行 · 日志文件 ' + logs.path }));
    }

    setChildren(view, out);
  }

  function sendTestWebhook(btn) {
    if (btn.disabled) return;
    btn.disabled = true;
    var old = btn.textContent;
    btn.textContent = '发送中…';
    api('actions/test-webhook', { method: 'POST', body: { event: state.testEvent || 'test' } }).then(function (res) {
      toast(res.message || '测试通知已发送', 'ok', 6000);
    }).catch(function (err) {
      toast(err.message || '测试通知发送失败', 'bad', 6000);
    }).then(function () {
      btn.disabled = false;
      btn.textContent = old;
      loadTab('notify', true);
    });
  }

  // ----- 立即领取 -----
  function runNow() {
    var o = state.data.overview;
    if (!o) return;
    api('actions/run-now', { method: 'POST', body: {} }).then(function (res) {
      toast(res.message || '已开始检查并领取', 'ok');
      if (!o.daemon) o.daemon = {};
      o.daemon.run_state = 'queued';
      renderShell();
      if (state.tab === 'free') renderFree();
      startRunPolling();
    }).catch(function (err) {
      toast(err.message || '无法立即执行', 'bad');
    });
  }

  function summarizeRun(lr) {
    if (!lr || !lr.status) return '领取任务已结束';
    var results = lr.results || [];
    var claimed = results.filter(function (r) { return r.status === 'claimed'; }).length;
    var owned = results.filter(function (r) { return r.status === 'already_owned'; }).length;
    var failed = results.filter(function (r) { return r.status === 'failed'; }).length;
    var head = RUN_STATUS_TEXT[lr.status] || lr.status;
    if (results.length) {
      var bits = [];
      if (claimed) bits.push('新领取 ' + claimed + ' 个');
      if (owned) bits.push('已在库 ' + owned + ' 个');
      if (failed) bits.push('失败 ' + failed + ' 个');
      if (bits.length) head += '：' + bits.join('，');
    }
    return head;
  }

  function stopRunPolling() {
    if (state.runTimer) { clearInterval(state.runTimer); state.runTimer = null; }
  }

  function startRunPolling() {
    stopRunPolling();
    var started = Date.now();
    state.runTimer = setInterval(function () {
      if (Date.now() - started > 6 * 60 * 1000) { stopRunPolling(); renderShell(); return; }
      api('overview').then(function (o) {
        state.data.overview = o;
        syncClock(o);
        var rs = o.daemon ? o.daemon.run_state : 'idle';
        if (rs === 'idle') {
          stopRunPolling();
          var lr = o.last_run || {};
          toast(summarizeRun(lr), (lr.failures || 0) > 0 ? 'bad' : 'ok', 7000);
          loadTab('notify', true);
          loadTab('history', true);
        }
        renderShell();
        if (state.tab === 'free') renderFree();
      }).catch(function () { /* 下次轮询再试 */ });
    }, 2000);
  }

  // ----- 设置页 -----
  function switchControl(id, label, checked) {
    return el('button', {
      type: 'button', id: id, class: 'switch', role: 'switch', 'aria-label': label,
      'aria-checked': checked ? 'true' : 'false',
      onclick: function (e) {
        var on = e.currentTarget.getAttribute('aria-checked') !== 'true';
        e.currentTarget.setAttribute('aria-checked', on ? 'true' : 'false');
        state.settingsDirty = true;
      }
    });
  }

  function isOn(id) {
    var n = document.getElementById(id);
    return !!(n && n.getAttribute('aria-checked') === 'true');
  }

  function formRow(id, label, hint, input) {
    return el('div', { class: 'form-row' },
      el('label', { class: 'form-label', for: id }, el('span', { text: label }), hint ? el('small', { text: hint }) : null),
      input,
      el('p', { class: 'field-error', id: 'err-' + id, hidden: true })
    );
  }

  function numberInput(id, value, min, max, step) {
    var input = el('input', { class: 'field', id: id, type: 'number', inputmode: 'numeric', value: String(value), min: String(min), max: String(max), step: String(step || 1) });
    input.addEventListener('input', function () { state.settingsDirty = true; });
    return input;
  }

  function renderSettingsFromData() {
    var view = $('#view');
    var s = state.data.settings;
    if (!s) { renderView(); return; }
    var out = [];
    var sch = s.schedule || {};

    // 定时任务
    out.push(el('h2', { class: 'list-section-header', text: '定时任务' }));
    var runInput = el('input', { class: 'field', id: 'set-run-times', type: 'text', inputmode: 'numeric', value: s.run_times_text || (s.run_times || []).join(','), placeholder: '例如 09:20,21:20', autocomplete: 'off' });
    runInput.addEventListener('input', function () { state.settingsDirty = true; });
    var upcomingList = el('ul', { class: 'run-list' }, (sch.upcoming_runs || []).map(function (r, idx) {
      return el('li', { class: idx === 0 ? 'is-next' : '', text: (idx === 0 ? '下次 ' : '') + fmtShort(new Date(r.epoch * 1000)) });
    }));
    out.push(el('div', { class: 'list' },
      formRow('set-run-times', '每日检查时间', '24 小时制 HH:MM，多个用逗号分隔（最多 12 个）', runInput),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '下次自动检查' }), el('small', { text: '按当前时间来算，保存后立即重排' })),
        el('span', { class: 'static-value is-long', text: whenText(sch.next_run_at) })),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label', style: { flex: '1' } }, el('span', { text: '接下来 5 次检查时间' }), upcomingList)),
      formRow('set-retry', '失败重试间隔（分钟）', '有失败项或未完成时，按这个间隔再次尝试（5–10080）', numberInput('set-retry', s.retry_cooldown_min, 5, 10080))
    ));

    // 领取行为
    out.push(el('h2', { class: 'list-section-header', text: '领取行为' }));
    out.push(el('div', { class: 'list' },
      formRow('set-page-timeout', '页面加载超时（秒）', '等待 Epic 结算页打开的最长时间（10–300）', numberInput('set-page-timeout', s.page_timeout, 10, 300)),
      formRow('set-claim-timeout', '下单等待超时（秒）', '点击下单后等待成功提示的最长时间（20–600）', numberInput('set-claim-timeout', s.claim_timeout, 20, 600)),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '试运行（DRY_RUN）' }), el('small', { text: '只走到下单按钮，不真正点击下单，用于测试流程' })),
        switchControl('set-dry-run', '试运行（不真正点击下单）', !!s.dry_run)),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '复用浏览器的 Epic 登录态' }), el('small', { text: 'CDP 地址：' + (s.cdp_base || '—') + ' · 区域 ' + (s.country || 'CN') + ' · 语言 ' + (s.locale || 'zh-CN') })),
        el('span', { class: 'static-value', text: '自动' }))
    ));

    // Webhook Hub 通知渠道
    out.push(el('h2', { class: 'list-section-header', text: '通知渠道（Webhook Hub）' }));
    var hookInput = el('input', {
      class: 'field', id: 'set-webhook', type: 'password', inputmode: 'url', autocomplete: 'off', spellcheck: 'false',
      placeholder: s.webhook_configured ? '已保存：' + s.webhook_masked + '（留空保持不变）' : 'http://<Webhook Hub 地址>/hook/epic-claimer/<Token>',
      value: ''
    });
    hookInput.addEventListener('input', function () { state.settingsDirty = true; });
    var specialInput = el('input', {
      class: 'field', id: 'set-webhook-special', type: 'password', inputmode: 'url', autocomplete: 'off', spellcheck: 'false',
      placeholder: s.webhook_special_configured ? '已保存：' + s.webhook_special_masked + '（留空保持不变）' : '可选：登录丢失 / 无法访问单独发到另一个 Webhook 接收 URL',
      value: ''
    });
    specialInput.addEventListener('input', function () { state.settingsDirty = true; });
    var clearBtn = el('button', { type: 'button', class: 'btn btn--danger', onclick: function () { armClear(clearBtn, 'webhook'); } }, '清除');
    clearBtn.disabled = !s.webhook_configured;
    var clearSpecialBtn = el('button', { type: 'button', class: 'btn btn--danger', onclick: function () { armClear(clearSpecialBtn, 'special'); } }, '清除');
    clearSpecialBtn.disabled = !s.webhook_special_configured;
    out.push(el('div', { class: 'list' },
      formRow('set-webhook', '统一通知渠道', '所有开启事件的默认接收 URL（推荐用 Webhook Hub 的 epic-claimer 会话）；留空表示不修改', hookInput),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '统一渠道状态' }), el('small', { text: s.webhook_configured ? '已配置：' + s.webhook_masked : '未配置，通知只写本地日志' })),
        clearBtn),
      formRow('set-webhook-special', '特殊告警渠道（可选）', '给「登录丢失 / 无法访问」额外加一个渠道，例如更醒目的邮箱 / PushPlus 会话；统一渠道仍会照常发送', specialInput),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '特殊渠道状态' }), el('small', { text: s.webhook_special_configured ? '已配置：' + s.webhook_special_masked : '未配置（仅用统一渠道）' })),
        clearSpecialBtn)
    ));

    // 通知事件（每个事件独立开关）
    out.push(el('h2', { class: 'list-section-header', text: '通知事件（独立开关）' }));
    var specialHint = s.webhook_special_configured ? '' : '（先配置特殊渠道 URL 才会生效）';
    out.push(el('div', { class: 'list' },
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '领取成功' }), el('small', { text: '成功领到新游戏时通知统一渠道' })),
        switchControl('set-notify-success', '领取成功通知', !!s.notify_success)),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '领取失败' }), el('small', { text: '下单失败 / 找不到按钮 / 超时 / 脚本异常等' })),
        switchControl('set-notify-failure', '领取失败通知', !!s.notify_failure)),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '登录丢失' }), el('small', { text: 'Epic 未登录或被安全验证拦截，通知统一渠道' })),
        switchControl('set-notify-login-lost', '登录丢失通知', !!s.notify_login_lost)),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '无法访问' }), el('small', { text: 'Epic 免费列表接口失败或 Chrome 浏览器 CDP 不可达，通知统一渠道' })),
        switchControl('set-notify-unreachable', '无法访问通知', !!s.notify_unreachable)),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '登录丢失 → 特殊渠道' }), el('small', { text: '额外发到特殊告警渠道' + specialHint })),
        switchControl('set-notify-special-login-lost', '登录丢失特殊渠道', !!s.notify_special_login_lost)),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '无法访问 → 特殊渠道' }), el('small', { text: '额外发到特殊告警渠道' + specialHint })),
        switchControl('set-notify-special-unreachable', '无法访问特殊渠道', !!s.notify_special_unreachable)),
      formRow('set-notify-cooldown', '相同事件通知冷却（小时）', '同一事件 / 原因重复触发时的静默时长，0 表示每次都推送（0–720）', numberInput('set-notify-cooldown', s.notify_cooldown_hours, 0, 720))
    ));

    // 心跳
    out.push(el('h2', { class: 'list-section-header', text: '心跳（失联监测）' }));
    out.push(el('div', { class: 'list' },
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '定时向统一渠道发送心跳' }), el('small', { text: '参考 clawhunt_vm：Webhook Hub 定时检查「最近 10 分钟没有心跳」时告警，用来发现应用停止运行 / NAS 断网' })),
        switchControl('set-heartbeat-enabled', '发送心跳', !!s.heartbeat_enabled)),
      formRow('set-heartbeat-interval', '心跳间隔（分钟）', '建议 5 分钟（1–1440）；Webhook Hub 心跳任务按 */5 检查最近 10 分钟', numberInput('set-heartbeat-interval', s.heartbeat_interval_min, 1, 1440)),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '心跳接收地址' }), el('small', { text: '使用上面的统一通知渠道 URL（WEBHOOK_URL）' })),
        el('span', { class: 'static-value', text: s.webhook_configured ? '统一渠道' : '未配置' }))
    ));

    var saveBtn = el('button', { type: 'button', class: 'btn btn--prominent btn--block', onclick: function () { saveSettings(saveBtn); } }, '保存设置');
    out.push(el('div', { class: 'form-actions' }, saveBtn, el('p', { class: 'form-hint', text: '配置文件：' + (s.env_file || 'epic-claimer.env') + '。保存后立即生效，不需要重启应用。' })));

    setChildren(view, out);
  }

  function armClear(btn, key) {
    if (btn.disabled) return;
    if (Date.now() - state.clearArm < 4000 && state.clearArmKey === key) {
      state.clearArm = 0;
      state.clearArmKey = '';
      clearWebhook(btn, key);
      return;
    }
    state.clearArm = Date.now();
    state.clearArmKey = key;
    var original = btn.textContent;
    btn.textContent = '再点一次';
    toast('再次点击才会清除已保存的' + (key === 'special' ? '特殊渠道' : '统一渠道') + ' URL', 'info');
    setTimeout(function () {
      if (btn.textContent === '再点一次') { btn.textContent = original; state.clearArm = 0; state.clearArmKey = ''; }
    }, 4000);
  }

  function clearWebhook(btn, key) {
    btn.disabled = true;
    var body = key === 'special' ? { clear_special_webhook: true } : { clear_webhook: true };
    api('settings', { method: 'POST', body: body }).then(function (res) {
      state.data.settings = res.settings;
      state.settingsDirty = false;
      toast(key === 'special' ? '已清除特殊渠道 URL' : '已清除统一渠道 URL', 'ok');
      loadTab('settings', true);
      loadTab('notify', true);
      loadTab('free', true);
    }).catch(function (err) {
      btn.disabled = false;
      toast(err.message || '清除失败', 'bad');
    });
  }

  function clearFieldErrors() {
    Array.prototype.forEach.call(document.querySelectorAll('.field-error'), function (n) { n.hidden = true; n.textContent = ''; });
    Array.prototype.forEach.call(document.querySelectorAll('.field.is-invalid'), function (n) { n.classList.remove('is-invalid'); });
  }

  var FIELD_IDS = {
    run_times: 'set-run-times',
    retry_cooldown_min: 'set-retry',
    notify_cooldown_hours: 'set-notify-cooldown',
    heartbeat_interval_min: 'set-heartbeat-interval',
    claim_timeout: 'set-claim-timeout',
    page_timeout: 'set-page-timeout',
    webhook_url: 'set-webhook',
    webhook_special_url: 'set-webhook-special'
  };

  function showFieldErrors(errors) {
    var first = null;
    Object.keys(errors || {}).forEach(function (key) {
      var inputId = FIELD_IDS[key] || ('set-' + key.replace(/_/g, '-'));
      var input = document.getElementById(inputId);
      var tip = document.getElementById('err-' + inputId);
      if (input) { input.classList.add('is-invalid'); if (!first) first = input; }
      if (tip) { tip.textContent = errors[key]; tip.hidden = false; } else if (input) {
        var p = el('p', { class: 'field-error', text: errors[key] });
        input.parentNode.insertBefore(p, input.nextSibling);
      }
    });
    if (first) first.focus();
  }

  function readNumber(id) {
    var n = document.getElementById(id);
    return n ? n.value.trim() : '';
  }

  function saveSettings(btn) {
    clearFieldErrors();
    var payload = {
      run_times: ($('#set-run-times') || {}).value || '',
      retry_cooldown_min: readNumber('set-retry'),
      notify_cooldown_hours: readNumber('set-notify-cooldown'),
      heartbeat_interval_min: readNumber('set-heartbeat-interval'),
      claim_timeout: readNumber('set-claim-timeout'),
      page_timeout: readNumber('set-page-timeout'),
      notify_success: isOn('set-notify-success'),
      notify_failure: isOn('set-notify-failure'),
      notify_login_lost: isOn('set-notify-login-lost'),
      notify_unreachable: isOn('set-notify-unreachable'),
      notify_special_login_lost: isOn('set-notify-special-login-lost'),
      notify_special_unreachable: isOn('set-notify-special-unreachable'),
      heartbeat_enabled: isOn('set-heartbeat-enabled'),
      dry_run: isOn('set-dry-run')
    };
    var hook = $('#set-webhook');
    if (hook && hook.value.trim()) payload.webhook_url = hook.value.trim();
    var hookSpecial = $('#set-webhook-special');
    if (hookSpecial && hookSpecial.value.trim()) payload.webhook_special_url = hookSpecial.value.trim();
    btn.disabled = true;
    api('settings', { method: 'POST', body: payload }).then(function (res) {
      state.data.settings = res.settings;
      state.settingsDirty = false;
      toast(res.message || '已保存并立即生效', 'ok');
      loadTab('settings', true);
      loadTab('free', true);
      loadTab('notify', true);
    }).catch(function (err) {
      if (err.body && err.body.errors && Object.keys(err.body.errors).length) {
        showFieldErrors(err.body.errors);
        toast(err.body.message || '请修正标红的项目后再保存', 'bad');
      } else {
        toast(err.message || '保存失败', 'bad');
      }
    }).then(function () { btn.disabled = false; });
  }

  // ----- 主循环 -----
  function refreshSilently() {
    if (document.hidden) return;
    if (state.runTimer) return;
    if (state.tab === 'settings') return;
    if (document.activeElement && /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) return;
    loadTab(state.tab, true);
    if (state.tab !== 'free') {
      // 通知/历史页也刷新概览，保持侧边栏与工具栏状态最新
      fetchEndpoint('overview').then(function (o) {
        state.data.overview = o;
        syncClock(o);
        renderShell();
      }).catch(function () {});
    }
  }

  function tickCountdown() {
    if (document.hidden) return;
    if (state.tab === 'free' && state.data.overview && !state.loading.free) {
      renderFree();
      renderShell();
    }
  }

  // ----- 飞牛宿主凭证 / 独立窗口引导 -----
  // 进入页面先尝试从浏览器获取 token：飞牛 Web 弹窗内通过官方 @trimjs/web-app 桥
  // （getSessionCredentials）向飞牛宿主申请会话凭证；独立窗口 / 普通浏览器没有宿主桥，
  // 取不到就提示用户如何在浏览器中操作（见 showBrowserBanner / showGate）。
  function tryHostCredentials() {
    if (!isEmbedded()) return Promise.resolve(null);
    return import(BASE + 'trim-web-app.js').then(function (mod) {
      var TrimApp = mod.TrimApp || mod.default;
      var app = new TrimApp({ appName: 'epic-claimer' });
      return app.initPromise.then(function () {
        if (app.isStandaloneWeb) return null;
        return app.getSessionCredentials().then(function (res) {
          var data = (res && res.data && typeof res.data === 'object') ? res.data : res;
          var tok = data && (data.token || data.secret) || '';
          return tok ? String(tok) : null;
        });
      });
    }).catch(function () { return null; });
  }

  function fetchAuthStatus() {
    var headers = { 'Accept': 'application/json' };
    if (state.apiToken) headers['X-Epic-Token'] = state.apiToken;
    return fetch(BASE + 'api/auth/status', { headers: headers }).then(function (r) { return r.json(); });
  }

  function showGate(message) {
    var gate = $('#bootstrap-gate');
    if (!gate) return;
    clear(gate);
    var input = el('input', {
      class: 'field', id: 'gate-token', type: 'password', placeholder: '粘贴访问令牌（只保存在本浏览器）',
      autocomplete: 'off', spellcheck: 'false'
    });
    var err = el('p', { class: 'gate-error', text: message || '' });
    var hintPath = (state.auth && state.auth.token_file_hint) || '';
    function submit() {
      var tok = input.value.trim();
      if (!tok) { err.textContent = '请先粘贴访问令牌'; input.focus(); return; }
      saveToken(tok);
      fetchAuthStatus().then(function (st) {
        state.auth = st;
        if (st.auth_required && !st.authenticated) {
          err.textContent = '访问令牌不正确，请核对 NAS 上的令牌文件后重试';
          return;
        }
        try { history.replaceState(null, '', location.pathname + location.hash); } catch (e) { /* ignore */ }
        startApp();
      }).catch(function () { err.textContent = '无法连接应用服务，请稍后再试'; });
    }
    var card = el('section', { class: 'gate-card', role: 'dialog', 'aria-modal': 'true', 'aria-label': '需要访问令牌或从飞牛打开' },
      el('h1', { class: 'gate-title', text: '请在飞牛中打开，或填写访问令牌' }),
      el('p', { class: 'gate-sub', text: '本应用默认只监听本机与飞牛桌面网关（app.sock），由飞牛统一校验登录态。当前浏览器没有携带飞牛登录凭证，也没有拿到应用访问令牌。' }),
      el('ol', { class: 'gate-steps' },
        el('li', {}, el('strong', { text: '飞牛 Web 弹窗（推荐）：' }), '在飞牛桌面点击「Epic 免费游戏」图标，应用会在飞牛 Web 弹窗里打开，自动复用登录态，无需任何配置。'),
        el('li', {}, el('strong', { text: '独立窗口 / 普通浏览器：' }), '先在同一浏览器登录飞牛 NAS（打开飞牛 Web 首页），再点击应用右上角「独立窗口」按钮。'),
        el('li', {}, el('strong', { text: '直接访问 39393 端口：' }), '在 NAS 查看 ', el('code', { text: hintPath || 'web-access-token.txt' }),
          '（或 epic-claimer.env 里的 WEB_ACCESS_TOKEN），把令牌粘贴到下方；也可以在地址后加 ', el('code', { text: '?token=令牌' }), '。')
      ),
      el('div', { class: 'gate-form' },
        el('label', { class: 'form-label', for: 'gate-token' }, el('span', { text: '访问令牌' })),
        input, err,
        el('div', { class: 'gate-actions' },
          el('button', { type: 'button', class: 'btn btn--prominent', onclick: submit }, '保存并进入'),
          el('button', { type: 'button', class: 'btn btn--tinted', onclick: function () { boot(); } }, '重新检测'),
          el('button', { type: 'button', class: 'btn btn--plain', onclick: openStandalone }, icon('external'), '独立窗口打开')
        )
      )
    );
    gate.appendChild(card);
    gate.hidden = false;
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') submit(); });
  }

  function showBrowserBanner() {
    var box = $('#browser-banner');
    if (!box) return;
    if (state.hostToken || state.browserHintDismissed) { box.hidden = true; return; }
    clear(box);
    box.appendChild(icon('info'));
    box.appendChild(el('div', { class: 'browser-banner-main' },
      el('span', { class: 'browser-banner-title', text: '未获取到飞牛宿主登录凭证' }),
      el('span', { class: 'browser-banner-sub', text: '已先尝试从浏览器获取 token，但当前窗口没有飞牛宿主桥（独立窗口、普通浏览器或飞牛版本不支持）。如页面数据加载失败，请先在同一浏览器登录飞牛 NAS，再点右上角「独立窗口」；推荐从飞牛桌面图标（Web 弹窗）打开。' })
    ));
    box.appendChild(el('div', { class: 'browser-banner-actions' },
      el('button', { type: 'button', class: 'btn btn--tinted', onclick: openStandalone }, '独立窗口'),
      el('button', { type: 'button', class: 'btn btn--plain', onclick: function () {
        state.browserHintDismissed = true;
        try { sessionStorage.setItem(HINT_KEY, '1'); } catch (e) { /* ignore */ }
        box.hidden = true;
      } }, '我知道了')
    ));
    box.hidden = false;
  }

  function startApp() {
    var gate = $('#bootstrap-gate');
    if (gate) gate.hidden = true;
    showBrowserBanner();
    initApp();
  }

  function boot() {
    state.embedded = isEmbedded();
    try { state.browserHintDismissed = sessionStorage.getItem(HINT_KEY) === '1'; } catch (e) { state.browserHintDismissed = false; }
    var qt = urlToken();
    if (qt) saveToken(qt);
    if (!state.apiToken) state.apiToken = storedToken();
    tryHostCredentials().then(function (tok) {
      state.hostToken = tok || '';
      return fetchAuthStatus().catch(function () { return { auth_required: false, authenticated: true }; });
    }).then(function (st) {
      state.auth = st || {};
      if (state.auth.auth_required && !state.auth.authenticated) {
        showGate(urlToken() ? '地址里的令牌无效或已过期，请重新填写' : '');
        return;
      }
      if (qt) { try { history.replaceState(null, '', location.pathname + location.hash); } catch (e) { /* ignore */ } }
      startApp();
    }).catch(function () { showGate('初始化失败，请刷新页面重试'); });
  }

  var appStarted = false;
  function initApp() {
    if (appStarted) return;
    appStarted = true;
    document.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('[data-tab]') : null;
      if (btn) switchTab(btn.dataset.tab, false);
    });
    window.addEventListener('hashchange', function () {
      var tab = tabFromHash();
      if (tab !== state.tab) switchTab(tab, true);
    });
    switchTab(tabFromHash(), true);
    if (state.tab !== 'free') loadTab('free', true); // 预取概览，供历史/通知页侧边栏和工具栏使用
    setInterval(refreshSilently, REFRESH_MS);
    setInterval(tickCountdown, TICK_MS);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
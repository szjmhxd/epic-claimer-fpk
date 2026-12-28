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

  var TITLES = { free: '免费', history: '历史', notify: '通知', logs: '日志', settings: '设置' };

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

  var LOGIN_META = {
    unchecked: { text: '尚未检测', cls: 'is-muted', icon: 'clock' },
    logged_in: { text: '已登录 Epic', cls: 'is-ok', icon: 'checkCircle' },
    not_logged_in: { text: '未登录 Epic', cls: 'is-bad', icon: 'alert' },
    security_check: { text: '被安全验证拦截', cls: 'is-bad', icon: 'alert' },
    unreachable: { text: '连不上 Chrome 浏览器', cls: 'is-bad', icon: 'alert' },
    unknown: { text: '无法确认登录状态', cls: 'is-warn', icon: 'alert' }
  };

  var ACCOUNT_STEPS = [
    '在飞牛应用中心打开「Chrome 浏览器」，访问 https://www.epicgames.com 登录 Epic 账号，并保留至少一个标签页不要关闭。',
    '如果登录验证过不去，到「设置 → Epic 登录态」从 Edge / Ego 导入已登录 Cookie，再回到这里重新检测。',
    '点「重新检测登录状态」；确认已登录后会自动核对 Epic 账号库（订单历史），之后只在缓存过期时再次探测。'
  ];

  var EVENT_TEXT = {
    claim_success: '领取成功',
    claim_failed: '领取失败',
    login_lost: '登录丢失',
    unreachable: '无法访问',
    heartbeat: '心跳',
    test: '测试通知'
  };

  var JOURNAL_ACTION_TEXT = {
    run_start: '开始运行', free_games: '获取免费列表', free_games_error: '获取免费列表失败',
    skip_done: '跳过已完成', cdp_connected: 'CDP 已连接', cdp_error: 'CDP 连接失败',
    browser_tab: '创建标签页', login_check: '检查登录态',
    library_match: '账号库已有', library_sync_start: '核对账号库', library_sync: '账号库已同步',
    library_error: '账号库同步失败',
    claim_start: '开始处理游戏', open_checkout: '打开结算页',
    toggle_agree: '勾选同意条款', toggle_agree_after: '勾选后页面',
    button_disabled: '按钮暂不可用', button_ready: '下单按钮可点击',
    click_order: '点击下单按钮', click_order_after: '点击后页面',
    click_order_retry: '重新点击下单', click_order_retry_after: '重试后页面',
    order_poll: '等待订单结果', reclick_skipped: '跳过重新点击',
    dry_run: '试运行未点击', result: '本游戏结果', claim_error: '领取异常',
    flow_error: '流程异常', error: '错误'
  };

  var JOURNAL_STATUS = {
    running: { text: '运行中', cls: 'is-info', icon: 'clock' },
    ok: { text: '已完成', cls: 'is-ok', icon: 'checkCircle' },
    failed: { text: '有失败项', cls: 'is-bad', icon: 'alert' },
    error: { text: '异常结束', cls: 'is-bad', icon: 'alert' },
    api_error: { text: 'Epic 接口失败', cls: 'is-bad', icon: 'alert' },
    no_free_games: { text: '无免费游戏', cls: 'is-muted', icon: 'minus' },
    all_done: { text: '均已领取', cls: 'is-ok', icon: 'checkCircle' },
    check_ok: { text: '检查正常', cls: 'is-ok', icon: 'checkCircle' },
    not_logged_in: { text: '未登录 Epic', cls: 'is-bad', icon: 'alert' },
    security_check: { text: '被安全验证拦截', cls: 'is-bad', icon: 'alert' },
    browser_unreachable: { text: 'CDP 不可达', cls: 'is-bad', icon: 'alert' }
  };

  var JOURNAL_TRIGGER_TEXT = {
    run_now: '手动触发', scheduled: '定时任务', retry: '失败重试',
    cli: '命令行', check: '检查', auto: '自动'
  };

  var JOURNAL_STATUS_GROUP = {
    ok: 'ok', all_done: 'ok', check_ok: 'ok',
    failed: 'issues', error: 'issues', api_error: 'issues', not_logged_in: 'issues',
    security_check: 'issues', browser_unreachable: 'issues',
    running: 'running'
  };

  var TABS = ['free', 'history', 'notify', 'logs', 'settings'];

  var state = {
    tab: 'free',
    embedded: false,
    testEvent: 'test',
    data: {
      overview: null,
      historyFree: null,
      historyClaimed: null,
      historyGiveaways: null,
      notifications: null,
      logs: null,
      debugFiles: null,
      settings: null,
      journalRuns: null,
      journalRun: null,
      agentKeys: null
    },
    loading: {},
    errors: {},
    loginProbing: false,
    librarySyncing: false,
    loginProbeError: '',
    libraryError: '',
    historySeg: 'free',
    historyQuery: '',
    claimedQuery: '',
    claimedFilter: 'all',
    giveawayQuery: '',
    giveawayFilter: 'all',
    giveawaySort: 'date',
    giveawayRefreshing: false,
    journalShots: [],
    shotViewerIndex: 0,
    settingsDirty: false,
    clock: { epoch: 0, at: 0 },
    runTimer: null,
    toastTimer: null,
    clearArm: 0,
    clearArmKey: '',
    selectedJournalId: '',
    journalUserPicked: false,
    loadingJournal: false,
    logsSeg: 'raw',
    logsAuto: true,
    logsLastFetch: 0,
    logsSig: '',
    journalSig: '',
    logsPolling: false,
    journalPolling: false,
    logsDetailOpen: false,
    rawQuery: '',
    rawKind: 'all',
    rawArchive: '',
    rawArchiveText: null,
    rawArchiveError: '',
    rawArchiveLoading: false,
    rawArchiveLines: 0,
    rawArchiveTruncated: false,
    journalQuery: '',
    journalFilter: 'all',
    settingsCat: 'schedule',
    settingsDetailOpen: false,
    disclaimerJump: false,
    agentKeyPlain: null,
    agentKeyBase: ''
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

  function isEmbedded() {
    try { return window.parent !== window; } catch (e) { return true; }
  }

  // 独立页面：在新标签页打开当前飞牛统一网关地址（如 https://<NAS>/app/epic-claimer/#/notify），
  // 飞牛网关会校验同一浏览器的飞牛登录态，所以不需要端口、也不需要应用访问令牌。
  function openStandalone() {
    var url = location.origin + BASE + (location.hash || ('#/' + state.tab));
    var a = document.createElement('a');
    a.href = url;
    a.target = '_blank';
    a.rel = 'noopener';
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function fileUrl(name) {
    return BASE + 'api/debug/file?name=' + encodeURIComponent(name);
  }

  function api(path, options) {
    var opts = Object.assign({ method: 'GET', headers: { 'Accept': 'application/json' } }, options || {});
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

  function fmtBytes(n) {
    n = Number(n) || 0;
    if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(2) + ' MB';
    if (n >= 1024) return (n / 1024).toFixed(1) + ' KB';
    return n + ' B';
  }

  function fmtMoney(cents) {
    var n = Number(cents);
    if (!isFinite(n) || n <= 0) return '—';
    try {
      return '$' + (n / 100).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    } catch (e) {
      return '$' + (n / 100).toFixed(2);
    }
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
    closeShotViewer();
    state.tab = tab;
    if (!keepHash && tabFromHash() !== tab) {
      try { history.replaceState(null, '', location.pathname + location.search + '#/' + tab); }
      catch (e) { location.hash = '#/' + tab; }
    }
    state.settingsDirty = false;
    if (tab === 'settings') state.settingsDetailOpen = false;
    if (tab === 'logs') state.logsDetailOpen = false;
    renderShell();
    loadTab(tab, false);
  }

  // ----- 加载 -----
  function needEndpoints(tab) {
    if (tab === 'free') return ['overview'];
    if (tab === 'history') return ['historyFree', 'historyClaimed', 'historyGiveaways'];
    if (tab === 'notify') return ['notifications', 'debugFiles'];
    if (tab === 'logs') return ['logs', 'journalRuns'];
    if (tab === 'settings') return ['settings', 'agentKeys'];
    return [];
  }

  function fetchEndpoint(name) {
    if (name === 'overview') return api('overview');
    if (name === 'historyFree') return api('history/free');
    if (name === 'historyClaimed') return api('history/claimed');
    if (name === 'historyGiveaways') return api('history/giveaways');
    if (name === 'notifications') return api('notifications');
    if (name === 'logs') return api('logs?lines=300');
    if (name === 'debugFiles') return api('debug/files');
    if (name === 'settings') return api('settings');
    if (name === 'journalRuns') return api('journal/runs?limit=20');
    if (name === 'agentKeys') return api('agent-keys');
    return Promise.reject(new Error('未知接口'));
  }

  function loadTab(tab, silent) {
    var names = needEndpoints(tab);
    // 直接打开非「免费」页签（如独立页面链接 #/notify）时也补拉一次 overview，侧栏底部计划信息才不会一直停在「正在读取计划…」
    if (tab !== 'free' && !state.data.overview) {
      fetchEndpoint('overview').then(function (data) {
        state.data.overview = data;
        syncClock(data);
        renderShell();
      }).catch(function () { /* 侧栏底部信息失败不影响当前页 */ });
    }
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
      if (tab === 'logs') {
        state.logsLastFetch = Date.now();
        state.logsSig = logSignature(state.data.logs);
        return refreshSelectedJournal().then(function () {
          state.journalSig = journalSignature();
        });
      }
    }).then(function () {
      state.loading[tab] = false;
      if (state.tab === tab) {
        if (tab === 'settings') renderSettingsFromData();
        else renderView();
        renderShell();
      }
    });
  }

  // ----- 运行轨迹：读取选中一次运行的详细步骤 -----
  function refreshSelectedJournal() {
    var runs = (state.data.journalRuns && state.data.journalRuns.runs) || [];
    var id = state.selectedJournalId;
    var exists = runs.some(function (r) { return r.id === id; });
    // 默认跟随最新一次运行；用户手动点选旧记录后保持其选择
    if ((!id || !exists) || (!state.journalUserPicked && runs.length)) {
      id = runs.length ? runs[0].id : '';
    }
    state.selectedJournalId = id;
    if (!id) { state.data.journalRun = null; return Promise.resolve(); }
    return api('journal/run?id=' + encodeURIComponent(id)).then(function (res) {
      if (state.selectedJournalId !== id) return;
      state.data.journalRun = res.run || null;
    }).catch(function () { /* 保留上一次详情，下一步刷新重试 */ });
  }

  function formatDuration(sec) {
    if (sec === null || sec === undefined || isNaN(Number(sec))) return '—';
    var n = Math.max(0, Math.round(Number(sec)));
    if (n < 60) return n + ' 秒';
    var m = Math.floor(n / 60), s = n % 60;
    if (m < 60) return m + ' 分' + (s ? ' ' + s + ' 秒' : '');
    var h = Math.floor(m / 60), mm = m % 60;
    return h + ' 小时' + (mm ? ' ' + mm + ' 分' : '');
  }

  function formatRemaining(sec) {
    if (sec === null || sec === undefined) return '';
    var n = Number(sec);
    if (!(n > 0)) return '已过期';
    if (n < 60) return '不到 1 分钟';
    var m = Math.floor(n / 60);
    if (m < 60) return m + ' 分钟';
    var h = Math.floor(m / 60), mm = m % 60;
    return h + ' 小时' + (mm ? ' ' + mm + ' 分' : '');
  }

  function journalStatusInfo(status) {
    var key = String(status || '');
    if (JOURNAL_STATUS[key]) return JOURNAL_STATUS[key];
    if (key.indexOf('login_') === 0) return { text: '登录态异常', cls: 'is-bad', icon: 'alert' };
    return { text: key || '未知', cls: 'is-muted', icon: 'minus' };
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
    var screenEl = $('.screen');
    if (screenEl) screenEl.classList.toggle('screen--wide', tab === 'logs' || tab === 'settings');

    var sub = '';
    var o = state.data.overview;
    if (tab === 'free' && o) sub = '每 15 秒自动刷新';
    else if (tab === 'history') {
      var hf = state.data.historyFree, hc = state.data.historyClaimed, hg = state.data.historyGiveaways;
      var parts = [];
      if (hf) parts.push('免费记录 ' + hf.total + ' 条');
      if (hc) parts.push('在库中 ' + hc.total + ' 款');
      if (hg) parts.push('Epic 送过 ' + hg.total + ' 款');
      sub = parts.join(' · ');
    } else if (tab === 'notify') sub = 'Webhook Hub 通知与运行记录';
    else if (tab === 'logs') sub = '实时刷新 · 日志定时切割';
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
      foot.appendChild(el('div', { class: 'mode-note' }, icon('checkCircle'),
        el('span', { text: state.embedded ? '飞牛 Web 弹窗 · 统一网关' : '独立页面 · 飞牛统一网关' })));
    } else {
      foot.appendChild(el('span', { text: '正在读取计划…' }));
    }
    foot.appendChild(el('p', { class: 'sidebar-disclaimer', text: '非 Epic 官方工具 · 自动领取可能违反 Epic 服务条款并导致账号风险，仅供个人学习研究，请自行评估。' }));

    // 工具栏：任何页签都可以「独立页面」在新标签页打开同一个飞牛网关地址（复用飞牛登录态）
    var actions = $('#toolbar-actions');
    clear(actions);
    actions.appendChild(el('button', {
      type: 'button', class: 'btn btn--tinted btn--compact',
      title: '在新标签页独立打开本页面（走飞牛统一网关，飞牛登录态自动复用）',
      'aria-label': '独立页面打开', onclick: openStandalone
    }, icon('external'), el('span', { class: 'btn-label', text: '独立页面打开' })));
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
    } else if (tab === 'logs') {
      actions.appendChild(el('button', { type: 'button', class: 'btn btn--tinted btn--compact', onclick: function () { refreshActiveLogs(true); } }, icon('refresh'), '刷新'));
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
    else if (tab === 'logs') renderLogs();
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

  // ----- 浏览器登录态 / Epic 账号库 -----
  function loginCheckedAt(login) {
    if (login.checked_at) {
      var d = parseIso(login.checked_at);
      if (d) return fmtClock(d) + ' 检测';
    }
    return '尚未检测';
  }

  function accountCard(o) {
    var login = (o && o.login) || {};
    var lib = (o && o.library) || {};
    var probing = !!state.loginProbing;
    var syncing = !!state.librarySyncing;
    var stateName = login.state || 'unknown';
    var meta = LOGIN_META[login.checked ? stateName : 'unchecked'] || LOGIN_META.unknown;
    if (probing) meta = { text: '正在检测…', cls: 'is-info', icon: 'clock' };

    var statusBits = [];
    statusBits.push(el('span', { class: 'tag ' + meta.cls },
      probing ? el('span', { class: 'spinner' }) : icon(meta.icon),
      el('span', { text: meta.text })));
    if (!probing && login.checked) {
      var checkedText = loginCheckedAt(login);
      if (login.elapsed_s) checkedText += ' · 耗时 ' + (Math.round(Number(login.elapsed_s) * 10) / 10) + ' 秒';
      statusBits.push(el('span', { class: 't-footnote t-secondary', text: checkedText }));
    }
    var loginMain = el('div', { class: 'account-main' },
      el('p', { class: 't-footnote t-secondary account-label', text: '浏览器登录状态' }),
      el('div', { class: 'account-status-line' }, statusBits),
      (!probing && login.detail) ? el('p', { class: 't-caption-1 t-secondary account-detail', text: login.detail }) : null,
      probing ? el('p', { class: 't-caption-1 t-secondary account-detail', text: '正在向飞牛 Chrome 浏览器询问登录态' + (lib.has_data ? '；账号库在未过期时会直接复用缓存。' : '，登录正常后会一并核对 Epic 账号库，首次约 5–15 秒。') }) : null
    );
    var loginBtn = el('button', {
      type: 'button', class: 'btn btn--tinted btn--compact', disabled: probing || syncing,
      onclick: function () { probeAccount(); }
    }, probing ? el('span', { class: 'spinner' }) : icon('refresh'), probing ? '检测中…' : '重新检测登录');

    var card = el('section', { class: 'card account-card', 'aria-label': '浏览器登录状态与 Epic 账号库' },
      el('div', { class: 'account-row' }, loginMain, loginBtn)
    );

    if (!probing && stateName !== 'logged_in') {
      if (login.hint) {
        card.appendChild(el('div', { class: 'notice' }, icon(login.checked ? 'alert' : 'info'), el('span', { text: login.hint })));
      }
      if (login.checked) {
        card.appendChild(el('ol', { class: 'account-steps' }, ACCOUNT_STEPS.map(function (text) {
          return el('li', { class: 't-footnote t-secondary', text: text });
        })));
      }
    }
    if (state.loginProbeError) {
      card.appendChild(el('div', { class: 'notice' }, icon('alert'), el('span', { text: '检测失败：' + state.loginProbeError + '，请确认应用服务正常后重试。' })));
    }

    // 账号库（订单历史）缓存状态
    var libHas = !!lib.has_data;
    var loginBlocked = !probing && !!login.checked && stateName !== 'logged_in';
    var libTag;
    if (syncing) {
      libTag = el('span', { class: 'tag is-info' }, el('span', { class: 'spinner' }), el('span', { text: '正在核对账号库…' }));
    } else if (!libHas) {
      libTag = el('span', { class: 'tag is-muted' }, icon('clock'), el('span', { text: '尚未同步' }));
    } else if (loginBlocked) {
      libTag = el('span', { class: 'tag is-warn' }, icon('clock'), el('span', { text: '缓存可用 · 需登录刷新' }));
    } else if (lib.stale) {
      libTag = el('span', { class: 'tag is-warn' }, icon('clock'), el('span', { text: '缓存已过期' }));
    } else if (lib.truncated) {
      libTag = el('span', { class: 'tag is-warn' }, icon('alert'), el('span', { text: '已同步 · 未读完' }));
    } else {
      libTag = el('span', { class: 'tag is-ok' }, icon('checkCircle'), el('span', { text: '已同步' }));
    }
    var libMeta = [];
    if (libHas) {
      libMeta.push('上次同步 ' + fmtDateTime(lib.synced_at));
      libMeta.push('共 ' + (lib.count || 0) + ' 个条目');
      if (lib.pages) libMeta.push('读取 ' + lib.pages + ' 页');
      if (lib.cache_hours) libMeta.push(lib.cache_hours + ' 小时内复用缓存');
      if (lib.source === 'epic_account_orders') libMeta.push('来源：Epic 订单历史');
    } else if (!syncing) {
      libMeta.push('登录正常后会自动读取 Epic 账号订单历史，核对当前与历史免费游戏是否已在库');
    }
    var libError = state.libraryError || lib.last_error || '';
    var libErrorIsLogin = loginBlocked && libError.indexOf('登录') >= 0;
    var libMain = el('div', { class: 'account-main' },
      el('p', { class: 't-footnote t-secondary account-label', text: 'Epic 账号库（免费游戏核对）' }),
      el('div', { class: 'account-status-line' }, libTag),
      libMeta.length ? el('p', { class: 't-caption-1 t-secondary account-detail', text: libMeta.join(' · ') }) : null,
      libHas && lib.truncated && !syncing ? el('p', { class: 't-caption-1 account-note' },
        icon('info'), el('span', { text: '订单历史达到读取上限，可能仍有更早的领取记录未读完；可稍后点「刷新账号库」重试。' })) : null,
      libError ? el('p', { class: 't-caption-1 ' + (libErrorIsLogin ? 'account-note' : 'account-error') },
        icon(libErrorIsLogin ? 'info' : 'alert'), el('span', { text: libError })) : null
    );
    var libBtn = el('button', {
      type: 'button', class: 'btn btn--tinted btn--compact', disabled: probing || syncing,
      onclick: function () { syncLibrary(); }
    }, syncing ? el('span', { class: 'spinner' }) : icon('refresh'), syncing ? '刷新中…' : '刷新账号库');

    card.appendChild(el('div', { class: 'account-divider' }));
    card.appendChild(el('div', { class: 'account-row' }, libMain, libBtn));
    return card;
  }

  function setAccountResult(res) {
    if (!res) return;
    if (state.data.overview) {
      if (res.login) state.data.overview.login = res.login;
      if (res.library) state.data.overview.library = res.library;
    }
    if (res.library_synced) state.libraryError = '';
    else if (res.library_error) state.libraryError = res.library_error;
    else state.libraryError = '';
  }

  function refreshAccountViews() {
    var jobs = [fetchEndpoint('overview').then(function (o) {
      state.data.overview = o;
      syncClock(o);
    }).catch(function () { /* 保留已有概览，下面按当前状态渲染 */ })];
    if (state.data.historyFree || state.tab === 'history') {
      ['historyFree', 'historyClaimed', 'historyGiveaways'].forEach(function (name) {
        jobs.push(fetchEndpoint(name).then(function (h) {
          state.data[name] = h;
        }).catch(function () { /* 保留已加载的历史数据 */ }));
      });
    }
    return Promise.all(jobs);
  }

  function renderAfterAccountChange() {
    if (state.tab === 'free') renderFree();
    else if (state.tab === 'history') renderHistory();
    else renderShell();
  }

  function probeAccount() {
    if (state.loginProbing || state.librarySyncing) return;
    state.loginProbing = true;
    state.loginProbeError = '';
    state.libraryError = '';
    renderAfterAccountChange();
    api('login/check', { method: 'POST', body: {} }).then(function (res) {
      setAccountResult(res);
      return refreshAccountViews();
    }).catch(function (err) {
      state.loginProbeError = err.message || '检测浏览器登录态失败';
    }).then(function () {
      state.loginProbing = false;
      renderAfterAccountChange();
    });
  }

  function syncLibrary() {
    if (state.loginProbing || state.librarySyncing) return;
    state.librarySyncing = true;
    state.libraryError = '';
    renderAfterAccountChange();
    api('library/sync', { method: 'POST', body: {} }).then(function (res) {
      setAccountResult(res);
      return refreshAccountViews();
    }).catch(function (err) {
      state.libraryError = err.message || '刷新账号库失败';
    }).then(function () {
      state.librarySyncing = false;
      renderAfterAccountChange();
    });
  }

  // ----- 免费页 -----
  function renderFree() {
    var view = $('#view');
    var o = state.data.overview;
    if (!o) { renderView(); return; }
    syncClock(o);
    var out = [];
    var c = o.counts || {};

    // 首先展示浏览器登录态与 Epic 账号库（进入页面即自动探测）
    out.push(accountCard(o));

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
      var claimedLine = '已由本软件领取';
      if (g.in_library) claimedLine += '，Epic 账号库已确认';
      if (g.updated_at) claimedLine += '（更新于 ' + fmtDateTime(g.updated_at) + '）';
      statusLines.push(el('small', { text: claimedLine }));
    } else if (g.status === 'already_owned') {
      if (g.status_source === 'library') {
        statusLines.push(el('small', { text: 'Epic 账号库（订单历史）里已有这款游戏，无需再领' + (g.library_checked_at ? ' · 同步于 ' + fmtDateTime(g.library_checked_at) : '') }));
      } else {
        statusLines.push(el('small', { text: '账号里已有这款游戏，无需再领' + (g.updated_at ? '（' + fmtDateTime(g.updated_at) + ' 确认）' : '') }));
      }
    } else if (g.status === 'pending') {
      var pendingLine = '还没领取，会在下一次自动检查或点击「立即领取」时尝试';
      if (g.in_library === false && g.library_checked_at) pendingLine = '当前 Epic 账号库（订单历史）里没有找到，会在下一次自动检查或点击「立即领取」时尝试';
      statusLines.push(el('small', { text: pendingLine }));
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
        el('span', { class: 't-caption-1', text: gameSourceText(g) }),
        el('a', { class: 'btn btn--plain btn--compact', href: g.store_url || 'https://store.epicgames.com/zh-CN/free-games', target: '_blank', rel: 'noopener noreferrer' }, '在 Epic 查看', icon('external'))
      )
    );

    return el('article', { class: 'game-card', dataset: { offer: g.offer_id || '' } }, cover, body);
  }

  function gameSourceText(g) {
    if (g.claimed_by_app) return '本次领取来源：本软件' + (g.in_library ? ' · Epic 账号库已确认' : '');
    if (g.status === 'already_owned') {
      if (g.status_source === 'library') return '状态来源：Epic 账号库（订单历史）';
      return '状态来源：本地领取记录';
    }
    if (g.status === 'failed') {
      return (g.in_library === false && g.library_checked_at) ? '状态来源：Epic 账号库未找到，领取失败' : '状态来源：领取失败';
    }
    if (g.in_library === false && g.library_checked_at && (g.status === 'pending' || g.status === 'missed')) {
      return '状态来源：Epic 账号库未找到，待领取';
    }
    return '状态来源：等待领取';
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
    if (g.status === 'already_owned' && g.status_source === 'library') subParts.push('Epic 账号库已确认');
    else if (g.library_checked_at && g.in_library === false && g.status !== 'claimed' && g.status !== 'already_owned' && g.status !== 'upcoming') subParts.push('Epic 账号库未找到');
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
  function historyFilters(opts) {
    var search = el('input', {
      class: 'field', type: 'search', placeholder: opts.placeholder, 'aria-label': opts.ariaLabel,
      value: opts.query, oninput: function (e) { opts.onQuery(e.target.value); }
    });
    var sel = el('select', {
      class: 'field filter-select', 'aria-label': opts.selectAria,
      onchange: function (e) { opts.onSelect(e.target.value); }
    }, opts.options.map(function (o) {
      return el('option', { value: o.value, text: o.label });
    }));
    sel.value = opts.value;
    var children = [search, sel];
    if (opts.sortOptions) {
      var sel2 = el('select', {
        class: 'field filter-select', 'aria-label': '排序方式',
        onchange: function (e) { opts.onSort(e.target.value); }
      }, opts.sortOptions.map(function (o) { return el('option', { value: o.value, text: o.label }); }));
      sel2.value = opts.sortValue;
      children.push(sel2);
    }
    return el('div', { class: 'history-filters' }, children);
  }

  function historyValueCard(hg) {
    var st = (hg && hg.stats) || {};
    var items = [
      el('div', { class: 'value-main' },
        el('span', { class: 'value-number', text: fmtMoney(st.owned_value_cents) }),
        el('span', { class: 'value-caption', text: '已领取免费游戏估值' })
      ),
      el('div', { class: 'value-item' },
        el('span', { class: 'value-item-num', text: (st.owned_count || 0) + ' / ' + (st.catalog_count || 0) }),
        el('span', { class: 'value-item-label', text: 'Epic 送过的 PC 游戏 · 已领取 / 全部' })
      ),
      el('div', { class: 'value-item' },
        el('span', { class: 'value-item-num', text: fmtMoney(st.catalog_value_cents) }),
        el('span', { class: 'value-item-label', text: '历史赠送总价值（' + (st.priced_count || 0) + ' 款有原价）' })
      )
    ];
    var card = el('section', { class: 'card value-card', 'aria-label': '游戏库价值统计' },
      el('p', { class: 't-footnote t-secondary', text: '游戏库价值（Epic 美区原价）' }),
      el('div', { class: 'value-grid' }, items)
    );
    if (st.library_count) {
      card.appendChild(el('p', { class: 'value-note t-caption-1 t-secondary',
        text: '按账号库 ' + st.library_count + ' 条游戏记录与 Epic 赠送历史匹配；未收录原价的游戏不计入估值，金额按美区原价参考。清单更新于 ' + (hg.updated_at || '—') }));
    }
    return card;
  }

  function giveawaySourceLabel(src) {
    if (String(src || '').indexOf('gh-proxy') >= 0) return 'gh-proxy 镜像';
    if (String(src || '').indexOf('jsdelivr') >= 0) return 'jsDelivr 镜像';
    return 'GitHub 直连';
  }

  function giveawaySyncRow(hg) {
    var s = (hg && hg.sync) || {};
    var parts = [];
    if (s.last_success_at) {
      parts.push('最近更新 ' + fmtDateTime(s.last_success_at) + (s.last_source ? '（' + giveawaySourceLabel(s.last_source) + '）' : ''));
    } else if (s.last_attempt_at) {
      parts.push('尚未成功在线更新，当前使用内置离线快照');
    } else {
      parts.push('尚未进行在线更新，当前使用内置离线快照');
    }
    if (s.enabled) {
      parts.push('每 ' + s.interval_hours + ' 小时自动更新');
      if (s.next_check_at) parts.push('下次 ' + fmtNice(s.next_check_at));
    } else {
      parts.push('自动更新已关闭');
    }
    if (s.last_added) parts.push('上次新增 ' + s.last_added + ' 款');
    var line = parts.join(' · ') + '。';
    var failed = !!s.last_error;
    if (failed) line += ' 最近失败：' + s.last_error + (s.next_check_at ? '（将于 ' + fmtNice(s.next_check_at) + ' 重试）' : '');
    var btn = el('button', {
      type: 'button', class: 'btn btn--tinted btn--compact', disabled: state.giveawayRefreshing,
      onclick: function () { refreshGiveawayCatalog(); }
    }, state.giveawayRefreshing ? '正在更新…' : '立即更新');
    return el('div', { class: 'giveaway-sync-row' },
      el('p', { class: 'form-hint' + (failed ? ' is-warn-text' : ''), text: line }),
      btn);
  }

  function refreshGiveawayCatalog() {
    if (state.giveawayRefreshing) return;
    state.giveawayRefreshing = true;
    if (state.tab === 'history') renderHistory();
    api('history/giveaways/refresh', { method: 'POST', body: {} }).then(function (res) {
      state.giveawayRefreshing = false;
      toast(res.message || '赠送目录已更新', 'ok');
      if (res.history) state.data.historyGiveaways = res.history;
      if (state.tab === 'history') renderHistory();
    }, function (err) {
      state.giveawayRefreshing = false;
      toast((err && err.message) || '赠送目录更新失败', 'bad');
      if (err && err.body && err.body.history) state.data.historyGiveaways = err.body.history;
      if (state.tab === 'history') renderHistory();
    });
  }

  function renderHistory() {
    var view = $('#view');
    var hf = state.data.historyFree, hc = state.data.historyClaimed, hg = state.data.historyGiveaways;
    if (!hf && !hc && !hg) { renderView(); return; }
    var out = [];

    if (state.loginProbing || state.librarySyncing) {
      out.push(el('p', { class: 'history-library-note t-footnote t-secondary' },
        el('span', { class: 'spinner' }), el('span', { text: '正在核对浏览器登录态与 Epic 账号库…' })));
    } else {
      var ov = state.data.overview || {};
      var login = ov.login || {};
      var lib = (hf && hf.library) || ov.library || {};
      if (lib.has_data) {
        var noteText = '「已领取 / 已在库」已与 Epic 账号库核对 · 上次同步 ' + fmtDateTime(lib.synced_at) + '（' + (lib.count || 0) + ' 个条目' + (lib.pages ? ' · 读取 ' + lib.pages + ' 页' : '') + '）';
        if (lib.truncated) noteText += ' · 订单历史未读完，更早的记录可能未包含';
        if (lib.stale) noteText += ' · 缓存已过期，可在「免费」页刷新';
        out.push(el('p', { class: 'history-library-note t-footnote t-secondary', text: noteText }));
      } else if (login.checked && login.state === 'logged_in') {
        out.push(el('p', { class: 'history-library-note t-footnote t-secondary', text: '尚未同步 Epic 账号库；当前领取状态仅来自本地记录，可在「免费」页刷新账号库。' }));
      }
      if (login.checked && login.state !== 'logged_in') {
        out.push(el('p', { class: 'history-library-note t-footnote is-warn', text: '浏览器登录态：' + ((LOGIN_META[login.state] || LOGIN_META.unknown).text) + '；历史页「已领取」仅来自本地记录，请到「免费」页查看登录指引。' }));
      }
    }

    if (hg && hg.total) out.push(historyValueCard(hg));

    var seg = el('div', { class: 'segmented segmented--three', role: 'group', 'aria-label': '历史类型' },
      el('button', { type: 'button', 'aria-pressed': state.historySeg === 'free' ? 'true' : 'false', onclick: function () { state.historySeg = 'free'; renderHistory(); } }, '免费记录 (' + (hf ? hf.total : 0) + ')'),
      el('button', { type: 'button', 'aria-pressed': state.historySeg === 'claimed' ? 'true' : 'false', onclick: function () { state.historySeg = 'claimed'; renderHistory(); } }, '在库中 (' + (hc ? hc.total : 0) + ')'),
      el('button', { type: 'button', 'aria-pressed': state.historySeg === 'giveaways' ? 'true' : 'false', onclick: function () { state.historySeg = 'giveaways'; renderHistory(); } }, 'Epic 送过 (' + (hg ? hg.total : 0) + ')')
    );
    out.push(seg);

    if (state.historySeg === 'free') {
      out.push(historyFilters({
        placeholder: '筛选游戏名称', ariaLabel: '筛选历史免费游戏', query: state.historyQuery,
        onQuery: function (v) { state.historyQuery = v; renderHistoryList(); },
        selectAria: '免费记录筛选', value: 'all', options: [{ value: 'all', label: '全部状态' }],
        onSelect: function () {}
      }));
    } else if (state.historySeg === 'claimed') {
      out.push(historyFilters({
        placeholder: '筛选在库游戏名称', ariaLabel: '筛选在库游戏', query: state.claimedQuery,
        onQuery: function (v) { state.claimedQuery = v; renderHistoryList(); },
        selectAria: '在库记录筛选', value: state.claimedFilter,
        options: [
          { value: 'all', label: '全部来源' },
          { value: 'app', label: '本软件领取' },
          { value: 'library', label: 'Epic 账号库' }
        ],
        onSelect: function (v) { state.claimedFilter = v; renderHistoryList(); }
      }));
    } else {
      out.push(historyFilters({
        placeholder: '筛选 Epic 送过的游戏', ariaLabel: '筛选 Epic 历史赠送游戏', query: state.giveawayQuery,
        onQuery: function (v) { state.giveawayQuery = v; renderHistoryList(); },
        selectAria: '赠送记录领取状态筛选', value: state.giveawayFilter,
        options: [
          { value: 'all', label: '全部领取状态' },
          { value: 'owned', label: '已领取' },
          { value: 'unowned', label: '未领取' }
        ],
        onSelect: function (v) { state.giveawayFilter = v; renderHistoryList(); },
        sortOptions: [
          { value: 'date', label: '按赠送日期' },
          { value: 'price', label: '按原价从高到低' },
          { value: 'title', label: '按名称' }
        ],
        sortValue: state.giveawaySort,
        onSort: function (v) { state.giveawaySort = v; renderHistoryList(); }
      }));
      out.push(giveawaySyncRow(hg));
    }
    out.push(el('div', { id: 'history-list' }));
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
    } else if (state.historySeg === 'claimed') {
      var hc = state.data.historyClaimed;
      var allRows = (hc && hc.items) || [];
      var cq = state.claimedQuery.trim().toLowerCase();
      var rows = allRows.filter(function (h) {
        if (cq && (h.title || '').toLowerCase().indexOf(cq) < 0) return false;
        if (state.claimedFilter === 'app' && h.source === 'library') return false;
        if (state.claimedFilter === 'library' && h.source === 'library') {
          return true;
        }
        if (state.claimedFilter === 'library') return false;
        return true;
      });
      if (!allRows.length) {
        box.appendChild(el('div', { class: 'empty' }, icon('gift'),
          el('span', { class: 'empty-title', text: '还没有在库记录' }),
          el('span', { class: 't-footnote', text: '成功领取、确认已在库或 Epic 账号库里的游戏会显示在这里；先在「免费」页刷新账号库。' })));
        return;
      }
      if (!rows.length) {
        box.appendChild(el('div', { class: 'empty' }, icon('gift'),
          el('span', { class: 'empty-title', text: '没有匹配的游戏' }),
          el('span', { class: 't-footnote', text: '换个关键词或筛选条件试试' })));
        return;
      }
      var libSynced = (hc && hc.library && hc.library.synced_at) || '';
      box.appendChild(el('div', { class: 'list' }, rows.map(function (h) {
        var isNew = h.status === 'claimed';
        var isAccountLib = h.source === 'library' || h.status === 'in_library';
        var subParts = [];
        if (h.acquired_at) {
          subParts.push((isAccountLib ? '入库于 ' : (isNew ? '领取于 ' : '记录于 ')) + fmtNice(h.acquired_at));
        } else if (isAccountLib) {
          subParts.push('入库时间未知');
        }
        if (isAccountLib) subParts.push('来自 Epic 账号库（订单历史）');
        if (h.promo_end) subParts.push('当期限免至 ' + fmtNice(h.promo_end));
        if (isAccountLib && libSynced && !h.acquired_at) subParts.push('同步于 ' + fmtDateTime(libSynced));
        var rowTag = isAccountLib
          ? el('span', { class: 'tag is-muted' }, icon('check'), el('span', { text: h.status_text || '账号库已拥有' }))
          : el('span', { class: 'tag ' + (isNew ? 'is-ok' : 'is-muted') }, icon(isNew ? 'checkCircle' : 'check'), el('span', { text: h.status_text || (isNew ? '新领取' : '当时已在库') }));
        var priceNode = h.price ? el('span', { class: 'row-price', text: fmtMoney(h.price) }) : null;
        return el('div', { class: 'list-row' },
          thumb(h),
          el('div', { class: 'row-main' },
            el('span', { class: 'row-title', text: h.title || '未命名游戏' }),
            el('span', { class: 'row-sub', text: subParts.join(' · ') })
          ),
          el('div', { class: 'row-end' }, rowTag, priceNode)
        );
      })));
      var foot = '按实际入库时间倒序（旧记录无入库时间时排在最后）。本软件领取 / 确认 ' + (hc.local_total != null ? hc.local_total : 0) + ' 条';
      if (hc.library_total) foot += '；另有 ' + hc.library_total + ' 款来自 Epic 账号库订单历史（含免费领取与购买';
      if (hc.library_order_count && hc.library_order_count !== hc.library_total) foot += '，共 ' + hc.library_order_count + ' 条订单、同款已合并';
      if (hc.library_total) foot += '）';
      foot += '。';
      if (cq || state.claimedFilter !== 'all') foot += '当前筛选显示 ' + rows.length + ' / ' + allRows.length + ' 条。';
      if (hc.library && hc.library.truncated) foot += '账号库订单历史尚未读完，更早的记录可能未包含。';
      if (hc.library && hc.library.stale) foot += '账号库缓存已过期，可到「免费」页刷新。';
      box.appendChild(el('p', { class: 'form-hint', text: foot }));
    } else {
      var hg = state.data.historyGiveaways;
      var all = (hg && hg.items) || [];
      var gq = state.giveawayQuery.trim().toLowerCase();
      var list = all.filter(function (g) {
        if (gq && (g.title || '').toLowerCase().indexOf(gq) < 0) return false;
        if (state.giveawayFilter === 'owned') return !!g.owned;
        if (state.giveawayFilter === 'unowned') return !g.owned;
        return true;
      });
      if (state.giveawaySort === 'price') {
        list.sort(function (a, b) {
          return (Number(b.price) || 0) - (Number(a.price) || 0) || String(a.title || '').localeCompare(String(b.title || ''));
        });
      } else if (state.giveawaySort === 'title') {
        list.sort(function (a, b) { return String(a.title || '').localeCompare(String(b.title || '')); });
      }
      if (!all.length) {
        box.appendChild(el('div', { class: 'empty' }, icon('gift'),
          el('span', { class: 'empty-title', text: '还没有 Epic 赠送历史' }),
          el('span', { class: 't-footnote', text: '内置赠送历史快照加载失败或为空，请稍后重试。' })));
        return;
      }
      if (!list.length) {
        box.appendChild(el('div', { class: 'empty' }, icon('gift'),
          el('span', { class: 'empty-title', text: '没有匹配的游戏' }),
          el('span', { class: 't-footnote', text: '换个关键词或筛选条件试试' })));
        return;
      }
      box.appendChild(el('div', { class: 'list' }, list.map(function (g) {
        var subBits = ['Epic 赠送 · 最近 ' + (g.latest_date || '—')];
        if (g.count > 1) subBits.push('共赠送 ' + g.count + ' 次');
        if (g.owned && g.acquired_at) subBits.push('入库于 ' + fmtNice(g.acquired_at));
        else if (g.owned) subBits.push('已在库中');
        var tag = g.owned
          ? el('span', { class: 'tag is-ok' }, icon('checkCircle'), el('span', { text: '已领取' }))
          : el('span', { class: 'tag is-muted' }, icon('clock'), el('span', { text: '未领取' }));
        var priceNode = g.price ? el('span', { class: 'row-price', text: fmtMoney(g.price) }) : null;
        return el('div', { class: 'list-row' },
          thumb({ title: g.title }),
          el('div', { class: 'row-main' },
            el('span', { class: 'row-title', text: g.title || '未命名游戏' }),
            el('span', { class: 'row-sub', text: subBits.join(' · ') })
          ),
          el('div', { class: 'row-end' }, tag, priceNode)
        );
      })));
      var gst = (hg && hg.stats) || {};
      var gfoot = '共 ' + (hg.total || 0) + ' 款 Epic 历史赠送的 PC 游戏（已领取 ' + (gst.owned_count || 0) + ' 款';
      if (gst.owned_priced_count) gfoot += '，其中 ' + gst.owned_priced_count + ' 款收录原价，合计 ' + fmtMoney(gst.owned_value_cents);
      gfoot += '）。';
      if (gq || state.giveawayFilter !== 'all') gfoot += '当前筛选显示 ' + list.length + ' / ' + all.length + ' 款。';
      gfoot += '原价为 Epic 美区标价，仅作参考。清单更新于 ' + ((hg && hg.updated_at) || '—') + '。';
      box.appendChild(el('p', { class: 'form-hint', text: gfoot }));
    }
  }

// ----- 日志页：每一步截图日志（运行轨迹，左侧列表 + 右侧详情） -----
  function journalStatusGroup(status) {
    var key = String(status || '');
    if (key.indexOf('login_') === 0) return 'issues';
    return JOURNAL_STATUS_GROUP[key] || 'other';
  }

  function selectJournal(id) {
    if (!id) return;
    state.selectedJournalId = id;
    state.journalUserPicked = true;
    state.loadingJournal = true;
    state.logsDetailOpen = true;
    if (state.tab === 'logs') renderLogs();
    api('journal/run?id=' + encodeURIComponent(id)).then(function (res) {
      if (state.selectedJournalId !== id) return;
      state.data.journalRun = res.run || null;
    }).catch(function (err) {
      toast(err.message || '读取运行轨迹失败', 'bad');
    }).then(function () {
      state.loadingJournal = false;
      state.journalSig = journalSignature();
      if (state.tab === 'logs') renderLogsKeepFocus();
    });
  }

  function reloadJournals() {
    api('journal/runs?limit=20').then(function (res) {
      state.data.journalRuns = res;
      return refreshSelectedJournal();
    }).then(function () {
      state.journalSig = journalSignature();
      if (state.tab === 'logs') { renderLogs(); renderShell(); }
    }).catch(function (err) {
      toast(err.message || '刷新运行轨迹失败', 'bad');
    });
  }

  function applyJournalFilter() {
    var q = (state.journalQuery || '').trim().toLowerCase();
    var f = state.journalFilter || 'all';
    var items = document.querySelectorAll('#journal-list-items .journal-run');
    var shown = 0;
    Array.prototype.forEach.call(items, function (item) {
      var match = (f === 'all' || item.dataset.group === f) && (!q || (item.dataset.search || '').indexOf(q) >= 0);
      item.hidden = !match;
      if (match) shown++;
    });
    var empty = $('#journal-list-empty');
    if (empty) empty.hidden = !(items.length && shown === 0);
    var count = $('#journal-list-count');
    if (count) count.textContent = (q || f !== 'all') ? ('显示 ' + shown + ' / ' + items.length + ' 次') : ('共 ' + items.length + ' 次');
  }

  function renderJournalListPane() {
    var data = state.data.journalRuns || {};
    var runs = (data.runs || []).slice(0, 20);
    var items = runs.map(function (r) {
      var active = r.id === state.selectedJournalId;
      var info = journalStatusInfo(r.status);
      var trig = JOURNAL_TRIGGER_TEXT[r.trigger] || r.trigger || '自动';
      var line = trig + (r.dry_run ? ' · 试运行' : '') + ' · ' + (r.step_count || 0) + ' 步 · ' + (r.screenshot_count || 0) + ' 张截图';
      if (r.duration_s !== null && r.duration_s !== undefined) line += ' · ' + formatDuration(r.duration_s);
      var search = [fmtDateTime(r.started_at), fmtDateTime(r.finished_at), trig, r.dry_run ? '试运行' : '', info.text, r.status || '', line].join(' ').toLowerCase();
      return el('button', {
        type: 'button', class: 'journal-run logs-list-item' + (active ? ' is-active' : ''),
        dataset: { journalId: r.id, group: journalStatusGroup(r.status), search: search },
        role: 'listitem', 'aria-pressed': active ? 'true' : 'false',
        onclick: function () { selectJournal(r.id); }
      },
        el('span', { class: 'journal-run-top' },
          el('span', { class: 'journal-run-time', text: fmtDateTime(r.started_at) }),
          el('span', { class: 'tag ' + info.cls }, icon(info.icon), el('span', { text: info.text }))),
        el('span', { class: 'journal-run-sub', text: line })
      );
    });
    var statusSel = el('select', { class: 'field logs-filter-select', id: 'journal-log-status', 'aria-label': '按状态筛选运行记录', onchange: function (e) { state.journalFilter = e.target.value || 'all'; applyJournalFilter(); } },
      el('option', { value: 'all' }, '全部状态'),
      el('option', { value: 'issues' }, '有失败 / 异常'),
      el('option', { value: 'ok' }, '已完成'),
      el('option', { value: 'running' }, '运行中'),
      el('option', { value: 'other' }, '其他'));
    statusSel.value = state.journalFilter || 'all';
    var searchInput = el('input', {
      class: 'field logs-filter-input', id: 'journal-log-filter', type: 'search',
      placeholder: '筛选日期、触发方式或状态', 'aria-label': '筛选运行记录',
      value: state.journalQuery || '',
      oninput: function (e) { state.journalQuery = e.target.value || ''; applyJournalFilter(); }
    });
    return el('aside', { class: 'card logs-list-pane', 'aria-label': '每一步截图日志列表' },
      el('div', { class: 'logs-list-head' },
        el('div', { class: 'logs-list-title' },
          el('span', { text: '运行记录' }),
          el('span', { class: 'logs-list-count', id: 'journal-list-count', text: '共 ' + runs.length + ' 次' })),
        searchInput,
        statusSel),
      runs.length
        ? el('div', { class: 'logs-list-scroll', id: 'journal-list-items', role: 'list', 'aria-label': '最近运行记录' }, items)
        : el('div', { class: 'logs-list-empty', id: 'journal-list-empty-raw', text: '还没有步骤截图日志' }),
      el('div', { class: 'logs-list-empty', id: 'journal-list-empty', hidden: true, text: '没有匹配的运行记录，调整筛选条件试试。' })
    );
  }

  // 本页截图预览（dialog 原生焦点圈定 + Esc 关闭 + 左右方向键切换）
  function ensureShotViewer() {
    var dlg = $('#shot-viewer');
    if (dlg) return dlg;
    dlg = el('dialog', { class: 'shot-viewer', id: 'shot-viewer', 'aria-label': '步骤截图预览' },
      el('div', { class: 'shot-viewer-inner' },
        el('div', { class: 'shot-viewer-bar' },
          el('div', { class: 'shot-viewer-meta' },
            el('span', { class: 'shot-viewer-title', id: 'shot-viewer-title' }),
            el('span', { class: 'shot-viewer-count', id: 'shot-viewer-count' })),
          el('div', { class: 'shot-viewer-actions' },
            el('button', { type: 'button', class: 'btn btn--plain btn--compact', id: 'shot-viewer-prev', 'aria-label': '上一张截图', onclick: function () { stepShotViewer(-1); } }, '上一张'),
            el('button', { type: 'button', class: 'btn btn--plain btn--compact', id: 'shot-viewer-next', 'aria-label': '下一张截图', onclick: function () { stepShotViewer(1); } }, '下一张'),
            el('a', { class: 'btn btn--plain btn--compact', id: 'shot-viewer-raw', target: '_blank', rel: 'noopener' }, '新标签页打开'),
            el('button', { type: 'button', class: 'btn btn--plain btn--compact shot-viewer-close', id: 'shot-viewer-close', 'aria-label': '关闭截图预览', onclick: function () { closeShotViewer(); } }, '关闭')
          )),
        el('div', { class: 'shot-viewer-stage' },
          el('img', { class: 'shot-viewer-img', id: 'shot-viewer-img', alt: '' })),
        el('p', { class: 'shot-viewer-caption', id: 'shot-viewer-caption' })));
    dlg.addEventListener('click', function (ev) { if (ev.target === dlg) closeShotViewer(); });
    dlg.addEventListener('keydown', function (ev) {
      if (ev.key === 'ArrowLeft') { ev.preventDefault(); stepShotViewer(-1); }
      else if (ev.key === 'ArrowRight') { ev.preventDefault(); stepShotViewer(1); }
    });
    document.body.appendChild(dlg);
    return dlg;
  }

  function updateShotViewer() {
    var dlg = $('#shot-viewer');
    var shots = state.journalShots || [];
    var item = shots[state.shotViewerIndex || 0];
    if (!dlg || !item) return;
    var img = $('#shot-viewer-img', dlg);
    img.src = item.url;
    img.alt = item.alt || '步骤截图';
    $('#shot-viewer-title', dlg).textContent = '步骤 ' + (item.n || '—') + ' · ' + (item.title || '截图');
    $('#shot-viewer-count', dlg).textContent = (state.shotViewerIndex + 1) + ' / ' + shots.length;
    $('#shot-viewer-caption', dlg).textContent = item.caption || '按 Esc 或点「关闭」返回日志';
    $('#shot-viewer-raw', dlg).href = item.url;
    $('#shot-viewer-prev', dlg).disabled = state.shotViewerIndex <= 0;
    $('#shot-viewer-next', dlg).disabled = state.shotViewerIndex >= shots.length - 1;
  }

  function openShotViewer(index) {
    var shots = state.journalShots || [];
    if (!shots.length) return;
    var idx = Math.max(0, Math.min(shots.length - 1, Number(index) || 0));
    state.shotViewerIndex = idx;
    var dlg = ensureShotViewer();
    updateShotViewer();
    if (typeof dlg.showModal === 'function') {
      if (!dlg.open) dlg.showModal();
    } else {
      dlg.setAttribute('open', '');
    }
    var closeBtn = $('#shot-viewer-close', dlg);
    if (closeBtn) closeBtn.focus();
  }

  function stepShotViewer(delta) {
    var shots = state.journalShots || [];
    if (!shots.length) return;
    var next = Math.max(0, Math.min(shots.length - 1, (state.shotViewerIndex || 0) + delta));
    if (next === state.shotViewerIndex) return;
    state.shotViewerIndex = next;
    updateShotViewer();
  }

  function closeShotViewer() {
    var dlg = $('#shot-viewer');
    if (!dlg) return;
    if (typeof dlg.close === 'function' && dlg.open) {
      try { dlg.close(); } catch (e) { dlg.removeAttribute('open'); }
    } else {
      dlg.removeAttribute('open');
    }
  }

  function renderJournalDetailPane() {
    var data = state.data.journalRuns || {};
    var runs = data.runs || [];
    var pane = el('div', { class: 'logs-detail-pane', id: 'journal-detail-pane' }, logsBackButton());
    if (!runs.length) {
      pane.appendChild(el('div', { class: 'card' },
        el('p', { class: 't-subhead t-secondary', text: '还没有步骤截图日志。点击「立即领取」或等到下次定时任务执行后，这里会实时出现每一步的操作记录与截图。' }),
        el('p', { class: 'form-hint', text: data.dir || '' })));
      return pane;
    }
    var jr = state.data.journalRun;
    if (state.loadingJournal && (!jr || jr.id !== state.selectedJournalId)) {
      pane.appendChild(el('div', { class: 'card' }, el('p', { class: 't-subhead t-secondary', text: '正在读取这次运行的轨迹…' })));
      return pane;
    }
    if (!jr || jr.id !== state.selectedJournalId) {
      pane.appendChild(el('div', { class: 'card' }, el('p', { class: 't-subhead t-secondary', text: '从左侧选择一次运行，查看每一步操作与截图。' })));
      return pane;
    }
    var jinfo = journalStatusInfo(jr.status);
    var jtrig = JOURNAL_TRIGGER_TEXT[jr.trigger] || jr.trigger || '自动';
    var steps = jr.steps || [];
    var shotItems = [];
    steps.forEach(function (st) {
      if (st.screenshot && st.screenshot_url) {
        var stTitle = JOURNAL_ACTION_TEXT[st.action] || st.action || '步骤';
        shotItems.push({
          url: BASE + st.screenshot_url,
          alt: '步骤 ' + (st.n || '') + ' 截图：' + stTitle,
          n: st.n || '',
          title: stTitle,
          caption: st.message || ''
        });
      }
    });
    state.journalShots = shotItems;
    var shotCursor = 0;
    var detailHead = el('div', { class: 'journal-detail-head' },
      el('div', { class: 'row-main' },
        el('span', { class: 'row-title', text: fmtDateTime(jr.started_at) + ' · ' + jtrig + (jr.dry_run ? '（试运行）' : '') }),
        el('span', { class: 'row-sub', text: '共 ' + steps.length + ' 步 · ' + formatDuration(jr.duration_s) + (jr.finished_at ? ' · 结束于 ' + fmtDateTime(jr.finished_at) : '') })),
      el('span', { class: 'tag ' + jinfo.cls }, icon(jinfo.icon), el('span', { text: jinfo.text })),
      jr.download_url ? el('a', { class: 'btn btn--plain btn--compact', href: BASE + jr.download_url, download: 'journal-' + jr.id + '.json' }, '下载 JSON') : null
    );
    var detailNodes = [detailHead];
    if (jr.error) {
      detailNodes.push(el('p', { class: 'journal-error', text: '错误：' + jr.error }));
    }
    if (!steps.length) {
      detailNodes.push(el('p', { class: 't-subhead t-secondary journal-no-steps', text: '这次运行没有记录到步骤（可能刚刚开始或轨迹文件被清理）。' }));
    } else {
      var stepNodes = steps.map(function (st) {
        var title = JOURNAL_ACTION_TEXT[st.action] || st.action || '步骤';
        var lv = st.level === 'error' ? ' is-error' : (st.level === 'warn' ? ' is-warn' : '');
        var head = el('div', { class: 'journal-step-head' },
          el('span', { class: 'journal-step-num', text: String(st.n || '') }),
          el('span', { class: 'journal-step-title', text: title }),
          el('span', { class: 'journal-step-time', text: '+' + (st.t !== undefined ? st.t + 's' : '') + ' · ' + (fmtClock(parseIso(st.time) || new Date()) || '') })
        );
        var body = [head];
        if (st.click) {
          body.push(el('div', { class: 'journal-click-chip' },
            el('span', { text: '点击坐标 (' + st.click.x + ', ' + st.click.y + ')' }),
            st.click.text ? el('span', { class: 'journal-click-target', text: '「' + st.click.text + '」' }) : null));
        }
        if (st.message) body.push(el('p', { class: 'journal-step-msg', text: st.message }));
        if (st.url) {
          body.push(el('p', { class: 'journal-url', text: (st.title ? st.title + ' · ' : '') + st.url }));
        }
        if (st.screenshot && st.screenshot_url) {
          var shotIdx = shotCursor++;
          var shot = shotItems[shotIdx];
          body.push(el('button', {
            type: 'button', class: 'journal-shot-link', title: '点击在当前页面放大查看截图',
            'aria-label': '放大查看' + shot.alt, 'aria-haspopup': 'dialog',
            onclick: function () { openShotViewer(shotIdx); }
          },
            el('img', { class: 'journal-shot', src: shot.url, alt: shot.alt, loading: 'lazy' }),
            el('span', { class: 'journal-shot-hint', text: '点击放大查看' })));
        }
        if (st.detail) {
          body.push(el('details', { class: 'journal-detail' },
            el('summary', { text: '页面文本 / 详情（' + String(st.detail).length + ' 字）' }),
            el('pre', { class: 'journal-text', tabindex: '0', text: String(st.detail) })));
        }
        return el('div', { class: 'journal-step' + lv }, body);
      });
      detailNodes.push(el('div', { class: 'journal-steps' }, stepNodes));
    }
    pane.appendChild(el('div', { class: 'card journal-card' }, detailNodes));
    pane.appendChild(el('p', { class: 'form-hint', text: '每次运行保存在数据目录的 journal/ 下（最多保留最近 30 次 / 30 天，每次最多 40 张截图）' }));
    return pane;
  }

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
        if (r.kind === 'expiry_reminder') evText = '领取提醒';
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

    // 运行日志与每一步截图已移到独立的「日志」页
    out.push(el('div', { class: 'list-section-header row-between' }, el('span', { text: '运行日志与步骤截图' })));
    out.push(el('section', { class: 'card' },
      el('p', { class: 't-subhead t-secondary', text: '纯文本运行日志与每一步截图日志已移到独立的「日志」页，支持实时刷新、暂停、下载归档与定时切割。' }),
      el('div', { class: 'form-actions' },
        el('button', { type: 'button', class: 'btn btn--tinted btn--block', onclick: function () { switchTab('logs'); } }, '打开日志页'))));

    // 失败截图 / 诊断文件（领取失败时自动保存页面文本 + 截图，方便后续优化）
    var dbg = state.data.debugFiles || {};
    var files = dbg.files || [];
    out.push(el('h2', { class: 'list-section-header', text: '失败截图与页面快照（' + (dbg.total || files.length) + '）' }));
    if (!files.length) {
      out.push(el('div', { class: 'card' },
        el('p', { class: 't-subhead t-secondary', text: '暂无诊断文件。领取失败、登录丢失或被安全验证拦截时，会自动保存当时的页面文本快照和 PNG 截图到应用数据目录 debug/，刷新后出现在这里。' }),
        el('p', { class: 'form-hint', text: dbg.dir || '' })));
    } else {
      var debugRows = files.slice(0, 24).map(function (f) {
        var isImg = f.kind === 'image';
        var url = fileUrl(f.name);
        var kb = f.size >= 1024 ? (f.size / 1024).toFixed(0) + ' KB' : (f.size || 0) + ' B';
        return el('div', { class: 'debug-item' },
          isImg
            ? el('a', { class: 'debug-thumb-link', href: url, target: '_blank', rel: 'noopener', title: '在新标签页查看原图' },
                el('img', { class: 'debug-thumb', src: url, alt: '失败截图 ' + f.name, loading: 'lazy' }))
            : el('span', { class: 'debug-icon', 'aria-hidden': 'true' }, icon('info')),
          el('div', { class: 'row-main' },
            el('a', { class: 'row-title debug-name', href: url, target: '_blank', rel: 'noopener', text: f.name }),
            el('span', { class: 'row-sub', text: fmtDateTime(f.mtime) + ' · ' + kb + (isImg ? ' · PNG 截图（点击看原图）' : ' · 页面文本快照')})),
          el('a', { class: 'btn btn--plain btn--compact', href: url + '&download=1', download: f.name, title: '下载该诊断文件' }, '下载')
        );
      });
      out.push(el('div', { class: 'list debug-list' }, debugRows));
      out.push(el('p', { class: 'form-hint', text: '共 ' + (dbg.total || files.length) + ' 个文件，显示最新 ' + Math.min(24, files.length) + ' 个 · 目录 ' + (dbg.dir || 'debug/') + '（自动保留最新 80 个）' }));
    }

    setChildren(view, out);
  }

// ----- 日志页（纯日志 / 每一步截图日志：左侧带筛选列表 + 右侧日志详情，实时刷新与定时切割） -----
  function fmtClockSec(d) {
    return pad(d.getHours()) + ':' + pad(d.getMinutes()) + ':' + pad(d.getSeconds());
  }

  function archivesSig(logs) {
    return ((logs && logs.archives) || []).map(function (a) { return a.name + ':' + a.size; }).join(',');
  }

  function logSignature(logs) {
    if (!logs) return '';
    var lines = logs.lines || [];
    var arch = archivesSig(logs);
    var rot = logs.rotation || {};
    return [logs.exists ? 1 : 0, logs.size || 0, logs.mtime_ts || 0, lines.length,
      lines.length ? lines[lines.length - 1] : '', arch, rot.next_rotate_at || '', rot.last_rotate_at || ''].join('|');
  }

  function journalSignature() {
    var runs = (state.data.journalRuns && state.data.journalRuns.runs) || [];
    var jr = state.data.journalRun;
    var rSig = runs.map(function (r) { return [r.id, r.status, r.step_count, r.screenshot_count].join(':'); }).join(',');
    var jSig = jr ? [jr.id, jr.status, (jr.steps || []).length, jr.finished_at || '', jr.error || ''].join(':') : '';
    return [rSig, state.selectedJournalId || '', jSig].join('|');
  }

  function logLiveState() {
    var runs = (state.data.journalRuns && state.data.journalRuns.runs) || [];
    if (!state.logsAuto) return { text: '自动刷新已暂停', cls: 'is-paused' };
    if (state.logsSeg === 'raw') return { text: '实时刷新中 · 每 2 秒自动更新', cls: '' };
    if (runs.length && runs[0].running) return { text: '正在运行 · 每 2 秒刷新每一步与截图', cls: '' };
    return { text: '实时刷新中 · 每 2 秒检查新运行', cls: '' };
  }

  function logHintText() {
    var logs = state.data.logs || {};
    var rot = logs.rotation || {};
    var keepDays = rot.journal_retention_days;
    if (keepDays === undefined || keepDays === null) keepDays = 30;
    var prefix = state.logsSeg === 'raw' ? '日志文件 logs/claimer.log · ' : '';
    return prefix + '每 ' + (rot.rotate_hours || 24) + ' 小时自动切割，保留最近 ' + (rot.keep_files || 14) + ' 份归档'
      + ' · 步骤截图轨迹保留 ' + (Number(keepDays) === 0 ? '不限天数' : keepDays + ' 天') + ' / 最多 30 次'
      + ' · 上次归档 ' + (rot.last_rotate_at ? fmtNice(rot.last_rotate_at) : '—')
      + ' · 下次 ' + (rot.next_rotate_at ? fmtNice(rot.next_rotate_at) : '—');
  }

  function updateLogHeaderLeaves() {
    var logs = state.data.logs || {};
    var live = logLiveState();
    var dot = $('#log-live-dot');
    if (dot) dot.className = 'log-live-dot' + (live.cls ? ' ' + live.cls : '');
    var lt = $('#log-live-text');
    if (lt) lt.textContent = live.text;
    var up = $('#log-updated-text');
    if (up) up.textContent = state.logsLastFetch ? ('最近更新 ' + fmtClockSec(new Date(state.logsLastFetch))) : '等待刷新';
    var fm = $('#log-file-meta');
    if (fm) {
      if (state.logsSeg === 'raw') {
        fm.textContent = 'claimer.log · ' + (logs.exists ? (fmtBytes(logs.size) + ' · 最近 ' + ((logs.lines || []).length) + ' 行') : '尚未生成');
      } else {
        var runs = (state.data.journalRuns && state.data.journalRuns.runs) || [];
        fm.textContent = '步骤轨迹 · 共 ' + runs.length + ' 次';
      }
    }
    var hint = $('#log-hint');
    if (hint) hint.textContent = logHintText();
  }

  function logControlCardChildren() {
    var logs = state.data.logs || {};
    var raw = state.logsSeg === 'raw';
    var live = logLiveState();
    return [
      el('div', { class: 'log-live-row' },
        el('span', { class: 'log-live-dot' + (live.cls ? ' ' + live.cls : ''), id: 'log-live-dot', 'aria-hidden': 'true' }),
        el('span', { class: 'log-live-text', id: 'log-live-text', text: live.text }),
        el('span', { class: 'log-updated-text', id: 'log-updated-text', text: state.logsLastFetch ? ('最近更新 ' + fmtClockSec(new Date(state.logsLastFetch))) : '等待刷新' }),
        el('span', { class: 'log-updated-text', id: 'log-file-meta', text: raw
          ? ('claimer.log · ' + (logs.exists ? (fmtBytes(logs.size) + ' · 最近 ' + ((logs.lines || []).length) + ' 行') : '尚未生成'))
          : ('步骤轨迹 · 共 ' + (((state.data.journalRuns || {}).runs || []).length) + ' 次') })
      ),
      el('div', { class: 'log-actions' },
        el('button', {
          type: 'button', id: 'log-toggle-auto', class: 'btn btn--plain btn--compact', 'aria-pressed': state.logsAuto ? 'true' : 'false',
          onclick: toggleLogsAuto, title: state.logsAuto ? '暂停自动刷新（仍可手动刷新）' : '恢复每 2 秒自动刷新'
        }, state.logsAuto ? '暂停自动刷新' : '继续自动刷新'),
        el('button', { type: 'button', class: 'btn btn--plain btn--compact', onclick: function () { refreshActiveLogs(true); } },
          icon('refresh'), '刷新'),
        raw ? el('button', { type: 'button', class: 'btn btn--tinted btn--compact', onclick: function (e) { rotateLogs(e.currentTarget); } }, '立即切割') : null,
        raw ? el('a', { class: 'btn btn--plain btn--compact', href: BASE + 'api/logs/download', download: 'claimer.log', title: '下载当前日志文件 claimer.log' }, '下载当前日志') : null
      ),
      el('p', { class: 'form-hint', id: 'log-hint', text: logHintText() })
    ];
  }

  function logControlCard() {
    return el('section', { class: 'card logs-control-card', id: 'logs-control-card', 'aria-label': '日志实时刷新与切割' }, logControlCardChildren());
  }

  function logsBackButton() {
    return el('button', {
      type: 'button', class: 'btn btn--plain btn--compact logs-back-btn', 'aria-label': '返回日志列表',
      onclick: function () { state.logsDetailOpen = false; renderLogs(); }
    }, '‹ 返回列表');
  }

  function logTerminalWrap(name, meta, preId, text, visible) {
    return el('div', { class: 'log-terminal-wrap' },
      el('div', { class: 'log-terminal-head' },
        el('span', { class: 'log-terminal-name', text: name }),
        el('span', { class: 'log-terminal-meta', text: meta })),
      el('pre', {
        class: 'log-block log-stream log-terminal', id: preId, tabindex: '0', 'aria-label': '日志内容',
        hidden: visible === false, text: text
      }));
  }

  function applyRawFilter() {
    var q = (state.rawQuery || '').trim().toLowerCase();
    var kind = state.rawKind || 'all';
    var items = document.querySelectorAll('#raw-list-items .logs-list-item');
    var shown = 0, archiveShown = 0, archiveTotal = 0;
    Array.prototype.forEach.call(items, function (item) {
      var k = item.dataset.kind || '';
      if (k === 'archive') archiveTotal++;
      var match = (kind === 'all' || k === kind) && (!q || (item.dataset.search || '').indexOf(q) >= 0);
      item.hidden = !match;
      if (match) {
        shown++;
        if (k === 'archive') archiveShown++;
      }
    });
    var label = $('#raw-archive-label');
    if (label) label.hidden = !(archiveTotal > 0 && (kind === 'all' || kind === 'archive') && archiveShown > 0);
    var empty = $('#raw-list-empty');
    if (empty) empty.hidden = !(items.length && shown === 0);
    var count = $('#raw-list-count');
    if (count) {
      count.textContent = (q || kind !== 'all') ? ('显示 ' + shown + ' / ' + items.length + ' 条')
        : (archiveTotal ? ('当前日志 + ' + archiveTotal + ' 份归档') : '仅当前日志');
    }
  }

  function renderRawListPane() {
    var logs = state.data.logs || {};
    var archives = logs.archives || [];
    var lines = logs.lines || [];
    var currentActive = !state.rawArchive;
    var currentItem = el('button', {
      type: 'button', class: 'logs-list-item' + (currentActive ? ' is-active' : ''),
      dataset: { kind: 'current', search: ('当前日志 claimer.log 实时 最新 ' + (logs.exists ? '有内容' : '尚未生成')).toLowerCase() },
      role: 'listitem', 'aria-pressed': currentActive ? 'true' : 'false',
      onclick: function () { selectRawArchive(''); }
    },
      el('span', { class: 'logs-item-top' },
        el('span', { class: 'logs-item-title', text: '当前日志' }),
        el('span', { class: 'log-list-live' }, el('span', { class: 'log-live-dot', 'aria-hidden': 'true' }), '实时')),
      el('span', { class: 'logs-item-sub', text: 'claimer.log · ' + (logs.exists ? (fmtBytes(logs.size) + ' · 最近 ' + lines.length + ' 行') : '尚未生成') })
    );
    var archiveItems = archives.map(function (a) {
      var active = state.rawArchive === a.name;
      var search = [a.name, fmtDateTime(a.mtime), fmtBytes(a.size), '历史归档'].join(' ').toLowerCase();
      return el('button', {
        type: 'button', class: 'logs-list-item' + (active ? ' is-active' : ''),
        dataset: { kind: 'archive', search: search },
        role: 'listitem', 'aria-pressed': active ? 'true' : 'false',
        onclick: function () { selectRawArchive(a.name || ''); }
      },
        el('span', { class: 'logs-item-title', text: a.name || '—' }),
        el('span', { class: 'logs-item-sub', text: fmtDateTime(a.mtime) + ' · ' + fmtBytes(a.size) })
      );
    });
    var listNodes = [currentItem, el('div', { class: 'logs-list-section', id: 'raw-archive-label', text: '历史归档（' + archives.length + '）' })].concat(archiveItems);
    var searchInput = el('input', {
      class: 'field logs-filter-input', id: 'raw-log-filter', type: 'search',
      placeholder: '筛选名称或日期', 'aria-label': '筛选日志列表',
      oninput: function (e) { state.rawQuery = e.target.value || ''; applyRawFilter(); }
    });
    searchInput.value = state.rawQuery || '';
    var kindSel = el('select', { class: 'field logs-filter-select', id: 'raw-log-kind', 'aria-label': '按日志类型筛选', onchange: function (e) { state.rawKind = e.target.value || 'all'; applyRawFilter(); } },
      el('option', { value: 'all' }, '全部（当前 + 归档）'),
      el('option', { value: 'current' }, '仅当前日志'),
      el('option', { value: 'archive' }, '仅历史归档'));
    kindSel.value = state.rawKind || 'all';
    return el('aside', { class: 'card logs-list-pane', 'aria-label': '日志文件列表' },
      el('div', { class: 'logs-list-head' },
        el('div', { class: 'logs-list-title' },
          el('span', { text: '日志列表' }),
          el('span', { class: 'logs-list-count', id: 'raw-list-count', text: '当前日志 + ' + archives.length + ' 份归档' })),
        searchInput,
        kindSel),
      el('div', { class: 'logs-list-scroll', id: 'raw-list-items', role: 'list', 'aria-label': '日志与历史归档' }, listNodes),
      el('div', { class: 'logs-list-empty', id: 'raw-list-empty', hidden: true, text: '没有匹配的日志，调整筛选条件试试。' })
    );
  }

  function renderRawDetailPane() {
    var logs = state.data.logs || {};
    var archives = logs.archives || [];
    var pane = el('div', { class: 'logs-detail-pane', id: 'raw-detail-pane' }, logsBackButton());
    if (state.rawArchive) {
      var selected = state.rawArchive;
      var meta = null;
      archives.forEach(function (a) { if (a.name === selected) meta = a; });
      var head = el('section', { class: 'card log-detail-card' },
        el('div', { class: 'logs-detail-head' },
          el('div', { class: 'row-main' },
            el('span', { class: 'row-title', text: selected }),
            el('span', { class: 'row-sub', text: (meta ? fmtDateTime(meta.mtime) + ' · ' + fmtBytes(meta.size) + ' · ' : '') + '历史归档 · 只读' })),
          el('a', {
            class: 'btn btn--plain btn--compact',
            href: BASE + (meta && meta.download_url ? meta.download_url : ('api/logs/archive?name=' + encodeURIComponent(selected))),
            download: selected, title: '下载这份归档日志'
          }, '下载归档')));
      pane.appendChild(head);
      var text, metaText;
      if (state.rawArchiveLoading) {
        text = '正在读取归档日志…';
        metaText = '加载中';
      } else if (state.rawArchiveError) {
        text = '读取失败：' + state.rawArchiveError;
        metaText = '读取失败';
      } else {
        text = state.rawArchiveText || '（归档日志为空）';
        metaText = state.rawArchiveTruncated ? ('最近 1500 行 / 共 ' + state.rawArchiveLines + ' 行') : (state.rawArchiveLines + ' 行');
      }
      pane.appendChild(logTerminalWrap(selected, metaText, 'log-archive-stream', text, true));
      pane.appendChild(el('p', { class: 'form-hint', text: '历史归档是只读静态内容；查看实时日志请选择左侧「当前日志」。' }));
      return pane;
    }
    var lines = logs.lines || [];
    var has = !!(logs.exists && lines.length);
    pane.appendChild(logControlCard());
    pane.appendChild(logTerminalWrap('logs/claimer.log', '实时 · ' + (logs.exists ? fmtBytes(logs.size) : '尚未生成'), 'log-stream', lines.join('\n'), has));
    pane.appendChild(el('div', { class: 'card', id: 'log-empty', hidden: has },
      el('p', { class: 't-subhead t-secondary', text: logs.exists === false ? '日志文件还未生成，守护进程运行后会自动出现；本页会实时刷新。' : '当前日志文件为空，新的运行日志会在几秒内自动显示。' }),
      el('p', { class: 'form-hint', text: logs.path || '' })));
    pane.appendChild(el('p', { class: 'form-hint', id: 'log-stream-foot', text: has
      ? ('显示最近 ' + lines.length + ' 行（自动跟随最新日志，向上翻阅时不会跳回底部）')
      : '当前日志文件 ' + (logs.path || 'logs/claimer.log') }));
    return pane;
  }

  function renderLogs() {
    var view = $('#view');
    if (!view) return;
    var out = [];
    out.push(el('div', { class: 'segmented', role: 'group', 'aria-label': '日志类型' },
      el('button', { type: 'button', 'aria-pressed': state.logsSeg === 'raw' ? 'true' : 'false', onclick: function () { setLogsSeg('raw'); } }, '纯日志'),
      el('button', { type: 'button', 'aria-pressed': state.logsSeg === 'journal' ? 'true' : 'false', onclick: function () { setLogsSeg('journal'); } }, '每一步截图日志')));
    var wb = el('div', { class: 'logs-workbench' + (state.logsDetailOpen ? ' is-detail' : ''), id: 'logs-workbench' });
    wb.dataset.archiveSig = archivesSig(state.data.logs || {});
    if (state.logsSeg === 'raw') {
      wb.appendChild(renderRawListPane());
      wb.appendChild(renderRawDetailPane());
    } else {
      wb.appendChild(renderJournalListPane());
      wb.appendChild(renderJournalDetailPane());
    }
    out.push(wb);
    setChildren(view, out);
    updateLogHeaderLeaves();
    if (state.logsSeg === 'raw') {
      applyRawFilter();
      if (!state.rawArchive) {
        var pre = $('#log-stream');
        if (pre && state.logsAuto) pre.scrollTop = pre.scrollHeight;
      }
    } else {
      applyJournalFilter();
    }
  }

  function renderLogsKeepFocus() {
    var active = document.activeElement;
    var id = active && active.id ? active.id : '';
    var pos = null;
    try { if (active && active.selectionStart !== null && active.selectionStart !== undefined) pos = active.selectionStart; } catch (e) { pos = null; }
    renderLogs();
    if (id) {
      var node = document.getElementById(id);
      if (node) {
        try {
          node.focus();
          if (pos !== null && node.setSelectionRange) node.setSelectionRange(pos, pos);
        } catch (e) { /* 忽略恢复焦点失败 */ }
      }
    }
  }

  function replaceLogsDetail() {
    var old = document.querySelector('.logs-detail-pane');
    if (!old || !old.parentNode) return;
    var next = state.logsSeg === 'raw' ? renderRawDetailPane() : renderJournalDetailPane();
    old.parentNode.replaceChild(next, old);
    if (state.logsSeg === 'raw' && !state.rawArchive) {
      var pre = $('#log-stream');
      if (pre && state.logsAuto) pre.scrollTop = pre.scrollHeight;
    }
  }

  function loadRawArchive(name) {
    fetch(BASE + 'api/logs/archive?name=' + encodeURIComponent(name) + '&inline=1', { cache: 'no-store', headers: { 'Accept': 'text/plain' } })
      .then(function (res) {
        if (!res.ok) {
          return res.json().catch(function () { return {}; }).then(function (body) {
            throw new Error((body && (body.message || body.error)) || ('读取归档失败（HTTP ' + res.status + '）'));
          });
        }
        return res.text();
      })
      .then(function (text) {
        if (state.rawArchive !== name) return;
        var lines = String(text || '').replace(/\r\n/g, '\n').split('\n');
        if (lines.length && lines[lines.length - 1] === '') lines.pop();
        state.rawArchiveLines = lines.length;
        state.rawArchiveTruncated = lines.length > 1500;
        state.rawArchiveText = (state.rawArchiveTruncated ? lines.slice(-1500) : lines).join('\n');
        state.rawArchiveLoading = false;
      })
      .catch(function (err) {
        if (state.rawArchive !== name) return;
        state.rawArchiveError = err.message || '读取归档失败';
        state.rawArchiveLoading = false;
      })
      .then(function () {
        if (state.tab === 'logs' && state.logsSeg === 'raw' && state.rawArchive === name) replaceLogsDetail();
      });
  }

  function selectRawArchive(name) {
    state.logsDetailOpen = true;
    if ((state.rawArchive || '') === (name || '')) { renderLogs(); return; }
    state.rawArchive = name || '';
    state.rawArchiveText = null;
    state.rawArchiveError = '';
    state.rawArchiveLines = 0;
    state.rawArchiveTruncated = false;
    state.rawArchiveLoading = !!name;
    renderLogs();
    if (name) loadRawArchive(name);
  }

  function setLogsSeg(seg) {
    if (state.logsSeg === seg) return;
    state.logsSeg = seg;
    state.logsDetailOpen = false;
    renderLogs();
    refreshActiveLogs(true);
  }

  function toggleLogsAuto() {
    state.logsAuto = !state.logsAuto;
    updateLogHeaderLeaves();
    var btn = $('#log-toggle-auto');
    if (btn) {
      btn.textContent = state.logsAuto ? '暂停自动刷新' : '继续自动刷新';
      btn.setAttribute('aria-pressed', state.logsAuto ? 'true' : 'false');
      btn.title = state.logsAuto ? '暂停自动刷新（仍可手动刷新）' : '恢复每 2 秒自动刷新';
    }
    if (state.logsAuto) refreshActiveLogs(true);
  }

  function updateRawLogDom(logs) {
    if (state.rawArchive) return;
    var wb = $('#logs-workbench');
    if (!wb) { renderLogs(); return; }
    if (wb.dataset.archiveSig !== archivesSig(logs)) { renderLogs(); return; }
    var pre = $('#log-stream');
    if (!pre) { renderLogs(); return; }
    var lines = logs.lines || [];
    var has = !!(logs.exists && lines.length);
    var atBottom = (pre.scrollHeight - pre.scrollTop - pre.clientHeight) < 48;
    var oldTop = pre.scrollTop;
    pre.textContent = lines.join('\n');
    pre.hidden = !has;
    pre.scrollTop = (state.logsAuto && atBottom) ? pre.scrollHeight : oldTop;
    var empty = $('#log-empty');
    if (empty) empty.hidden = has;
    var foot = $('#log-stream-foot');
    if (foot) foot.textContent = has
      ? ('显示最近 ' + lines.length + ' 行（自动跟随最新日志，向上翻阅时不会跳回底部）')
      : ('当前日志文件 ' + (logs.path || 'logs/claimer.log'));
    var meta = document.querySelector('#raw-detail-pane .log-terminal-meta');
    if (meta) meta.textContent = '实时 · ' + (logs.exists ? fmtBytes(logs.size) : '尚未生成');
    updateLogHeaderLeaves();
  }

  function refreshLogsLive(force) {
    if (state.logsPolling) return Promise.resolve();
    if (!force && !state.logsAuto) return Promise.resolve();
    state.logsPolling = true;
    return api('logs?lines=300').then(function (data) {
      var oldSig = state.logsSig || '';
      state.data.logs = data;
      state.logsSig = logSignature(data);
      state.logsLastFetch = Date.now();
      if (state.tab === 'logs' && state.logsSeg === 'raw') {
        var wb = $('#logs-workbench');
        if (!wb) { renderLogs(); }
        else if (state.rawArchive) {
          var archives = data.archives || [];
          var still = archives.some(function (a) { return a.name === state.rawArchive; });
          if (!still) {
            state.rawArchive = '';
            state.rawArchiveText = null;
            state.rawArchiveError = '';
            state.rawArchiveLoading = false;
            renderLogs();
            toast('所选归档已被清理，已切回当前日志', 'info');
          } else if (wb.dataset.archiveSig !== archivesSig(data)) {
            renderLogs();
          } else {
            updateLogHeaderLeaves();
          }
        } else if (force || state.logsSig !== oldSig) {
          updateRawLogDom(data);
        } else {
          updateLogHeaderLeaves();
        }
      }
    }).catch(function (err) {
      if (force) toast(err.message || '刷新日志失败', 'bad');
    }).then(function () { state.logsPolling = false; });
  }

  function refreshJournalLive(force) {
    if (state.journalPolling) return Promise.resolve();
    if (!force && !state.logsAuto) return Promise.resolve();
    state.journalPolling = true;
    return api('journal/runs?limit=20').then(function (res) {
      var oldSig = state.journalSig || '';
      state.data.journalRuns = res;
      return refreshSelectedJournal().then(function () {
        state.journalSig = journalSignature();
        state.logsLastFetch = Date.now();
        if (state.tab === 'logs' && state.logsSeg === 'journal') {
          if (!document.getElementById('logs-workbench')) renderLogs();
          else if (force || state.journalSig !== oldSig) renderLogsKeepFocus();
          else updateLogHeaderLeaves();
        }
      });
    }).catch(function (err) {
      if (force) toast(err.message || '刷新步骤日志失败', 'bad');
    }).then(function () { state.journalPolling = false; });
  }

  function refreshActiveLogs(force) {
    if (state.tab !== 'logs') {
      if (state.tab === 'notify') loadTab('notify', false);
      return Promise.resolve();
    }
    if (state.logsSeg === 'journal') return refreshJournalLive(force);
    return refreshLogsLive(force);
  }

  function rotateLogs(btn) {
    if (btn) btn.disabled = true;
    api('logs/rotate', { method: 'POST', body: {} }).then(function (res) {
      state.data.logs = res;
      state.logsSig = logSignature(res);
      state.logsLastFetch = Date.now();
      state.rawArchive = '';
      state.rawArchiveText = null;
      state.rawArchiveError = '';
      state.rawArchiveLoading = false;
      toast(res.message || '日志已切割归档', 'ok', 5500);
      renderLogs();
    }).catch(function (err) {
      toast(err.message || '切割日志失败', 'bad');
    }).then(function () {
      if (btn) btn.disabled = false;
    });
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

  // ----- Agent API 高权限 Key -----
  function agentApiBase(srv) {
    var host = (srv && srv.host) ? String(srv.host) : '0.0.0.0';
    var port = (srv && srv.port) ? srv.port : 8640;
    if (host === '0.0.0.0' || host === '::' || host === '') host = location.hostname || 'NAS-IP';
    return 'http://' + host + ':' + port;
  }

  function copyText(text, btn) {
    function done() {
      toast('已复制到剪贴板', 'ok');
      if (btn) {
        var old = btn.textContent;
        btn.textContent = '已复制';
        setTimeout(function () { if (btn) btn.textContent = old; }, 1600);
      }
    }
    function fallback() {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.className = 'visually-hidden';
      document.body.appendChild(ta);
      ta.select();
      try { document.execCommand('copy'); done(); }
      catch (e) { toast('复制失败，请手动选择 Key 文本复制', 'bad'); }
      ta.remove();
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done).catch(fallback);
    } else {
      fallback();
    }
  }

  function renderAgentKeysSection() {
    var host = document.getElementById('agent-keys-section');
    if (!host) return;
    var ak = state.data.agentKeys || {};
    var keys = ak.keys || [];
    var srv = ak.server || { running: false, host: '0.0.0.0', port: ak.default_port || 8640, error: '' };
    var out = [];
    out.push(el('h2', { class: 'list-section-header', text: 'Agent API 高权限密钥' }));
    out.push(el('div', { class: 'list' },
      el('div', { class: 'import-block' },
        el('p', { class: 'import-text', text: '生成带有效期的高权限临时 Key，让 Agent 通过独立 API 实时读取运行状态、运行轨迹与每步截图、日志，并可触发立即领取。明文只显示一次，服务端只保存 SHA-256；到期或吊销后立即返回 401。' }),
        el('p', { class: 'form-hint', text: srv.running
          ? ('Agent API 正在监听 ' + agentApiBase(srv) + '/api/agent/*（请求头 Authorization: Bearer <Key>）')
          : ('Agent API 尚未监听：生成第一个有效 Key 后会自动监听独立端口 ' + (srv.port || ak.default_port || 8640) + '；管理页面本身仍只走飞牛统一网关，不占端口。') }),
        srv.error ? el('p', { class: 'agent-key-error', text: '监听异常：' + srv.error }) : null,
        el('p', { class: 'form-hint', text: '常用接口：GET /api/agent/status · /journal/latest · /journal/file?run=&name= · /logs · POST /api/agent/actions/run-now（实时轮询建议 1–2 秒）' })
      )));

    if (state.agentKeyPlain) {
      var token = state.agentKeyPlain;
      var copyBtn = el('button', { type: 'button', class: 'btn btn--tinted btn--compact', onclick: function () { copyText(token, copyBtn); } }, '复制 Key');
      out.push(el('div', { class: 'list agent-key-plain' },
        el('div', { class: 'import-block' },
          el('p', { class: 'agent-key-plain-title', text: '新 Key 明文只显示这一次，请立即复制保存（刷新或离开页面后不再显示）' }),
          el('code', { class: 'code-inline agent-key-code', text: token }),
          el('div', { class: 'import-row' },
            copyBtn,
            el('button', { type: 'button', class: 'btn btn--plain btn--compact', onclick: function () { state.agentKeyPlain = null; renderAgentKeysSection(); } }, '我已保存，隐藏')),
          state.agentKeyBase ? el('p', { class: 'form-hint', text: 'API 地址：' + state.agentKeyBase + '/api/agent' }) : null,
          state.agentKeyBase ? el('code', { class: 'code-inline agent-key-code', text: 'curl -H "Authorization: Bearer ' + token.slice(0, 12) + '…" ' + state.agentKeyBase + '/api/agent/status' }) : null
        )));
    }

    var nameInput = el('input', { class: 'field', id: 'agent-key-name', type: 'text', maxlength: '60', placeholder: '例如：调试领取 / Trae Agent', autocomplete: 'off' });
    var ttlInput = el('input', { class: 'field', id: 'agent-key-ttl', type: 'number', min: '1', max: '1440', step: '1', value: '60', inputmode: 'numeric' });
    var ttlMin = ak.min_ttl_minutes || 1, ttlMax = ak.max_ttl_minutes || 1440, ttlDefault = ak.default_ttl_minutes || 60;
    var createBtn = el('button', { type: 'button', class: 'btn btn--tinted', onclick: function () { createAgentKey(createBtn, nameInput, ttlInput, ttlMin, ttlMax); } }, '生成高权限 Key');
    out.push(el('div', { class: 'list' },
      formRow('agent-key-name', '用途 / 领取人', '会写入日志，用来区分是哪位 Agent 在调用', nameInput),
      formRow('agent-key-ttl', '有效期（分钟）', '默认 ' + ttlDefault + ' 分钟，范围 ' + ttlMin + '–' + ttlMax + ' 分钟（最长 24 小时）；到期自动失效', ttlInput),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '权限范围' }), el('small', { text: '高权限：读取全部监控数据 + 触发立即领取 / 测试通知 / 心跳；不能管理其他 Key' })),
        el('span', { class: 'static-value', text: '读取 + 触发' })),
      el('div', { class: 'form-static' },
        el('div', { class: 'static-label' }, el('span', { text: '已生成的 Key' }), el('small', { text: keys.length ? '共 ' + keys.length + ' 条记录（含已过期 / 已吊销）' : '暂无' })),
        createBtn)
    ));

    if (keys.length) {
      var keyRows = keys.map(function (k) {
        var active = k.status === 'active';
        var stText = active ? '有效' : (k.status === 'expired' ? '已过期' : '已吊销');
        var sub = '前缀 ' + k.prefix + ' · 有效期 ' + k.ttl_minutes + ' 分钟 · 到期 ' + fmtDateTime(k.expires_at);
        if (active) sub += '（剩余 ' + formatRemaining(k.remaining_sec) + '）';
        sub += k.last_used_at ? (' · 最近使用 ' + fmtDateTime(k.last_used_at)) : ' · 尚未使用';
        var row = el('div', { class: 'agent-key-row' },
          el('div', { class: 'row-main' },
            el('span', { class: 'row-title', text: k.name }),
            el('span', { class: 'row-sub', text: sub })),
          el('span', { class: 'tag ' + (active ? 'is-ok' : (k.status === 'expired' ? 'is-warn' : 'is-muted')) },
            icon(active ? 'checkCircle' : (k.status === 'expired' ? 'clock' : 'minus')),
            el('span', { text: stText })));
        if (active) {
          var rb = el('button', { type: 'button', class: 'btn btn--danger btn--compact', onclick: function () { armRevoke(rb, k.id, k.name); } }, '吊销');
          row.appendChild(rb);
        }
        return row;
      });
      out.push(el('div', { class: 'list agent-key-list' }, keyRows));
    }
    out.push(el('p', { class: 'form-hint', text: 'Key 保存在数据目录 agent_keys.json（只存 SHA-256 摘要）；Agent 调用时带 Authorization: Bearer epk_... 或 X-API-Key。' }));
    setChildren(host, out);
  }

  function createAgentKey(btn, nameInput, ttlInput, ttlMin, ttlMax) {
    if (btn.disabled) return;
    var name = (nameInput.value || '').trim();
    if (!name) { toast('请填写用途 / 领取人名称', 'bad'); nameInput.focus(); return; }
    var ttl = parseInt(ttlInput.value, 10);
    if (isNaN(ttl) || ttl < ttlMin || ttl > ttlMax) {
      toast('有效期应为 ' + ttlMin + '–' + ttlMax + ' 分钟的整数', 'bad');
      ttlInput.focus();
      return;
    }
    btn.disabled = true;
    api('agent-keys', { method: 'POST', body: { name: name, ttl_minutes: ttl } }).then(function (res) {
      state.agentKeyPlain = res.key || '';
      state.agentKeyBase = agentApiBase(res.server || (state.data.agentKeys && state.data.agentKeys.server) || {});
      state.data.agentKeys = Object.assign({}, state.data.agentKeys || {}, {
        keys: res.keys || [],
        server: res.server || (state.data.agentKeys && state.data.agentKeys.server) || {}
      });
      nameInput.value = '';
      toast(res.message || '已生成高权限 Key', 'ok', 6000);
      renderAgentKeysSection();
      var plain = document.querySelector('.agent-key-plain');
      if (plain && plain.scrollIntoView) plain.scrollIntoView({ block: 'nearest' });
    }).catch(function (err) {
      toast(err.message || '生成 Key 失败', 'bad', 5000);
    }).then(function () { btn.disabled = false; });
  }

  function revokeAgentKey(btn, id, name) {
    btn.disabled = true;
    api('agent-keys/revoke', { method: 'POST', body: { id: id } }).then(function (res) {
      state.data.agentKeys = Object.assign({}, state.data.agentKeys || {}, {
        keys: res.keys || [],
        server: res.server || (state.data.agentKeys && state.data.agentKeys.server) || {}
      });
      toast('已吊销「' + name + '」的 Key；如它在页面里显示过，请同时刷新', 'ok', 5000);
      renderAgentKeysSection();
    }).catch(function (err) {
      btn.disabled = false;
      toast(err.message || '吊销失败', 'bad');
    });
  }

  function armRevoke(btn, id, name) {
    if (btn.dataset.armed === '1') { revokeAgentKey(btn, id, name); return; }
    btn.dataset.armed = '1';
    var old = btn.textContent;
    btn.textContent = '确认吊销';
    toast('再次点击将吊销「' + name + '」的 Key', 'info');
    setTimeout(function () {
      if (btn && btn.dataset.armed === '1') { btn.dataset.armed = ''; btn.textContent = old; }
    }, 4000);
  }

function settingsNavCategories(s) {
    var sch = s.schedule || {};
    var times = s.run_times_text || (s.run_times || []).join(',') || '未设置';
    var login = (state.data.overview && state.data.overview.login) || {};
    var loginSub = login.checked
      ? (login.state === 'logged_in' ? '当前已登录 Epic' : '当前未登录，需重新检测或导入')
      : '从 Ego / Chrome 导入 Cookie';
    var keepDays = Number(s.journal_retention_days);
    return [
      { id: 'schedule', title: '定时任务', sub: '每日 ' + times + ' · 状态检查 ' + (s.daily_check_time || '关闭') + ' · 赠送目录 ' + (Number(s.giveaway_update_hours) > 0 ? '每 ' + s.giveaway_update_hours + ' 小时更新' : '仅手动更新') },
      { id: 'claim', title: '领取行为', sub: '超时 ' + s.page_timeout + 's / ' + s.claim_timeout + 's · 缓存 ' + s.library_cache_hours + 'h' },
      { id: 'login', title: 'Epic 登录态', sub: loginSub },
      { id: 'notify', title: '通知与心跳', sub: (s.webhook_configured ? '统一渠道已配置' : '统一渠道未配置') + ' · ' + (s.heartbeat_enabled ? '心跳每 ' + s.heartbeat_interval_min + ' 分钟' : '心跳关闭') },
      { id: 'logs', title: '日志与归档', sub: '每 ' + s.log_rotate_hours + ' 小时切割 · 保留 ' + s.log_keep_files + ' 份 · 轨迹 ' + (keepDays === 0 ? '不限天数' : keepDays + ' 天') },
      { id: 'agent', title: 'Agent API', sub: '高权限临时 Key 与独立监听端口' },
      { id: 'disclaimer', title: '免责声明', sub: '非 Epic 官方工具 · 使用前请阅读' }
    ];
  }

  function isNarrowLayout() {
    try { return !!(window.matchMedia && window.matchMedia('(max-width: 899px)').matches); }
    catch (e) { return false; }
  }

  function setSettingsCat(cat, open) {
    state.settingsCat = cat || 'schedule';
    if (open === false) state.settingsDetailOpen = false;
    else if (open && isNarrowLayout()) state.settingsDetailOpen = true;
    var wb = document.querySelector('.settings-workbench');
    if (!wb) return;
    wb.classList.toggle('is-detail', !!state.settingsDetailOpen);
    Array.prototype.forEach.call(wb.querySelectorAll('.settings-nav-item'), function (btn) {
      var active = btn.dataset.settingsCat === state.settingsCat;
      btn.classList.toggle('is-active', active);
      if (active) btn.setAttribute('aria-current', 'page');
      else btn.removeAttribute('aria-current');
    });
    Array.prototype.forEach.call(wb.querySelectorAll('.settings-panel'), function (panel) {
      panel.hidden = panel.dataset.settingsCat !== state.settingsCat;
    });
    var savebar = wb.querySelector('.settings-savebar');
    if (savebar) savebar.hidden = state.settingsCat === 'disclaimer';
    if (open && isNarrowLayout()) {
      try { window.scrollTo(0, 0); } catch (e) { /* 忽略滚动失败 */ }
    }
  }

  function renderSettingsFromData() {
    var view = $('#view');
    var s = state.data.settings;
    if (!s) { renderView(); return; }
    var sch = s.schedule || {};
    var categories = settingsNavCategories(s);
    var active = state.settingsCat || 'schedule';
    if (!categories.some(function (c) { return c.id === active; })) active = 'schedule';
    state.settingsCat = active;

    // ---- 定时任务 ----
    var runInput = el('input', { class: 'field', id: 'set-run-times', type: 'text', inputmode: 'numeric', value: s.run_times_text || (s.run_times || []).join(','), placeholder: '例如 09:20,21:20', autocomplete: 'off' });
    runInput.addEventListener('input', function () { state.settingsDirty = true; });
    var upcomingList = el('ul', { class: 'run-list' }, (sch.upcoming_runs || []).map(function (r, idx) {
      return el('li', { class: idx === 0 ? 'is-next' : '', text: (idx === 0 ? '下次 ' : '') + fmtShort(new Date(r.epoch * 1000)) });
    }));
    var dailyInput = el('input', { class: 'field', id: 'set-daily-check', type: 'text', inputmode: 'numeric', value: s.daily_check_time || '', placeholder: '18:00（留空关闭）', autocomplete: 'off' });
    dailyInput.addEventListener('input', function () { state.settingsDirty = true; });
    var activeReminders = sch.active_reminders || [];
    var reminderNowText = activeReminders.length
      ? activeReminders.map(function (r) { return '《' + r.title + '》已发 ' + r.count + '/' + r.total + '，下次 ' + whenText(r.next_ts); }).join('；')
      : '暂无待发送提醒';
    var schedulePanel = [
      el('h2', { class: 'list-section-header', text: '定时任务' }),
      el('div', { class: 'list' },
        formRow('set-run-times', '每日检查时间', '24 小时制 HH:MM，多个用逗号分隔（最多 12 个）', runInput),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '下次自动检查' }), el('small', { text: '按当前时间来算，保存后立即重排' })),
          el('span', { class: 'static-value is-long', text: whenText(sch.next_run_at) })),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label', style: { flex: '1' } }, el('span', { text: '接下来 5 次检查时间' }), upcomingList)),
        formRow('set-daily-check', '每日领取状态检查时间', '遇到安全验证中断后，每天此时间核对一次是否已领取（默认 18:00；留空关闭）；有效期最后一天 18:00 起会提醒', dailyInput),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '下次状态检查' }), el('small', { text: '只核对是否已领取，不自动重试撞验证' })),
          el('span', { class: 'static-value is-long', text: whenText(sch.next_daily_check_at) })),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '未领取提醒' }), el('small', { text: '有效期最后一天 18:00 发送第 1 次、之后每小时一次共 3 次；仅一天有效期的游戏检测到未领取后立即发送第 1 次，之后每小时一次共 3 次' })),
          switchControl('set-reminder-enabled', '开启未领取到期提醒', !!s.reminder_enabled)),
        formRow('set-reminder-count', '提醒次数', '每场限免最多提醒几次（1–12，默认 3）', numberInput('set-reminder-count', s.reminder_count, 1, 12)),
        formRow('set-reminder-interval', '提醒间隔（分钟）', '多次提醒之间的间隔（5–1440，默认 60 分钟）', numberInput('set-reminder-interval', s.reminder_interval_min, 5, 1440)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '当前提醒进度' }), el('small', { text: '领取成功后自动停止后续提醒' })),
          el('span', { class: 'static-value is-long', text: reminderNowText })),
        formRow('set-retry', '失败重试间隔（分钟）', '有失败项或未完成时，按这个间隔再次尝试（5–10080）；遇到安全验证会中断并停止自动重试', numberInput('set-retry', s.retry_cooldown_min, 5, 10080)),
        formRow('set-giveaway-update', '历史赠送目录更新周期（小时）', '定时从公开清单拉取 Epic 历史赠送记录并补全原价（0–168）；0 表示只在「历史 → Epic 送过」里手动更新。全部来源失败时会按「无法访问」发通知，并继续使用本地目录', numberInput('set-giveaway-update', s.giveaway_update_hours, 0, 168))
      )
    ];

    // ---- 领取行为 ----
    var claimPanel = [
      el('h2', { class: 'list-section-header', text: '领取行为' }),
      el('div', { class: 'list' },
        formRow('set-page-timeout', '页面加载超时（秒）', '等待 Epic 结算页打开的最长时间（10–300）', numberInput('set-page-timeout', s.page_timeout, 10, 300)),
        formRow('set-claim-timeout', '下单等待超时（秒）', '点击下单后等待成功提示的最长时间（20–600）', numberInput('set-claim-timeout', s.claim_timeout, 20, 600)),
        formRow('set-library-cache', '账号库缓存时长（小时）', '登录后读取 Epic 订单历史核对是否已在库，期限内复用 library.json 不重复探测；0 表示每次刷新（0–168）', numberInput('set-library-cache', s.library_cache_hours, 0, 168)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '试运行（DRY_RUN）' }), el('small', { text: '只走到下单按钮，不真正点击下单，用于测试流程' })),
          switchControl('set-dry-run', '试运行（不真正点击下单）', !!s.dry_run)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '复用浏览器的 Epic 登录态' }), el('small', { text: 'CDP 地址：' + (s.cdp_base || '—') + ' · 区域 ' + (s.country || 'CN') + ' · 语言 ' + (s.locale || 'zh-CN') })),
          el('span', { class: 'static-value', text: '自动' }))
      )
    ];

    // ---- Epic 登录态导入 ----
    var cookieFile = el('input', {
      class: 'field file-field', id: 'set-cookie-file', type: 'file', accept: '.json,application/json',
      'aria-describedby': 'import-status'
    });
    var importBtn = el('button', { type: 'button', class: 'btn btn--tinted', onclick: function () { importCookies(importBtn); } }, '导入登录态');
    var loginPanel = [
      el('h2', { class: 'list-section-header', text: 'Epic 登录态（从 Ego / Chrome 导入）' }),
      el('div', { class: 'list' },
        el('div', { class: 'import-block' },
          el('p', { class: 'import-text', text: '在飞牛「Chrome 浏览器」里过不了 Epic 登录验证时，可以用本机 Ego / Chrome 已登录的 Cookie 替换过去。Cookie 只写入飞牛 Chrome 浏览器，不会保存到 NAS 磁盘或日志里。' }),
          el('ol', { class: 'import-steps' },
            el('li', { text: '在 Ego / Chrome 打开 store.epicgames.com 登录 Epic，确认右上角能看到账号头像，然后关闭浏览器窗口' }),
            el('li', {}, '在电脑的项目目录运行 ', el('code', { class: 'code-inline', text: 'python scripts/export_epic_cookies.py --browser ego --output epic-cookies.json' })),
            el('li', { text: '回到本页选择生成的 epic-cookies.json，点「导入登录态」；约 10–45 秒后自动验证是否已登录 Epic' })),
          el('div', { class: 'import-row' },
            el('label', { class: 'visually-hidden', for: 'set-cookie-file', text: '选择导出的 Epic Cookie JSON 文件' }),
            cookieFile,
            importBtn))),
      el('p', { class: 'import-status', id: 'import-status', role: 'status', 'aria-live': 'polite', text: '尚未导入。请选择从 Ego / Chrome 导出的 epic-cookies.json。' })
    ];

    // ---- 通知与心跳 ----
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
    var specialHint = s.webhook_special_configured ? '' : '（先配置特殊渠道 URL 才会生效）';
    var notifyPanel = [
      el('h2', { class: 'list-section-header', text: '通知渠道（Webhook Hub）' }),
      el('div', { class: 'list' },
        formRow('set-webhook', '统一通知渠道', '所有开启事件的默认接收 URL（推荐用 Webhook Hub 的 epic-claimer 会话）；留空表示不修改', hookInput),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '统一渠道状态' }), el('small', { text: s.webhook_configured ? '已配置：' + s.webhook_masked : '未配置，通知只写本地日志' })),
          clearBtn),
        formRow('set-webhook-special', '特殊告警渠道（可选）', '给「登录丢失 / 无法访问」额外加一个渠道，例如更醒目的邮箱 / PushPlus 会话；统一渠道仍会照常发送', specialInput),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '特殊渠道状态' }), el('small', { text: s.webhook_special_configured ? '已配置：' + s.webhook_special_masked : '未配置（仅用统一渠道）' })),
          clearSpecialBtn)),
      el('h2', { class: 'list-section-header', text: '通知事件（独立开关）' }),
      el('div', { class: 'list' },
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '领取成功' }), el('small', { text: '成功领到新游戏时通知统一渠道' })),
          switchControl('set-notify-success', '领取成功通知', !!s.notify_success)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '领取失败 / 领取提醒' }), el('small', { text: '下单失败 / 找不到按钮 / 超时 / 脚本异常等；未领取到期提醒也通过此事件发送' })),
          switchControl('set-notify-failure', '领取失败通知', !!s.notify_failure)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '登录丢失' }), el('small', { text: 'Epic 未登录或被安全验证拦截，通知统一渠道' })),
          switchControl('set-notify-login-lost', '登录丢失通知', !!s.notify_login_lost)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '无法访问' }), el('small', { text: 'Epic 免费列表接口失败、历史赠送目录全部来源同步失败或 Chrome 浏览器 CDP 不可达，通知统一渠道' })),
          switchControl('set-notify-unreachable', '无法访问通知', !!s.notify_unreachable)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '登录丢失 → 特殊渠道' }), el('small', { text: '额外发到特殊告警渠道' + specialHint })),
          switchControl('set-notify-special-login-lost', '登录丢失特殊渠道', !!s.notify_special_login_lost)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '无法访问 → 特殊渠道' }), el('small', { text: '额外发到特殊告警渠道' + specialHint })),
          switchControl('set-notify-special-unreachable', '无法访问特殊渠道', !!s.notify_special_unreachable)),
        formRow('set-notify-cooldown', '相同事件通知冷却（小时）', '同一事件 / 原因重复触发时的静默时长，0 表示每次都推送（0–720）', numberInput('set-notify-cooldown', s.notify_cooldown_hours, 0, 720))),
      el('h2', { class: 'list-section-header', text: '心跳（失联监测）' }),
      el('div', { class: 'list' },
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '定时向统一渠道发送心跳' }), el('small', { text: '参考 clawhunt_vm：Webhook Hub 定时检查「最近 10 分钟没有心跳」时告警，用来发现应用停止运行 / NAS 断网' })),
          switchControl('set-heartbeat-enabled', '发送心跳', !!s.heartbeat_enabled)),
        formRow('set-heartbeat-interval', '心跳间隔（分钟）', '建议 5 分钟（1–1440）；Webhook Hub 心跳任务按 */5 检查最近 10 分钟', numberInput('set-heartbeat-interval', s.heartbeat_interval_min, 1, 1440)),
        el('div', { class: 'form-static' },
          el('div', { class: 'static-label' }, el('span', { text: '心跳接收地址' }), el('small', { text: '使用上面的统一通知渠道 URL（WEBHOOK_URL）' })),
          el('span', { class: 'static-value', text: s.webhook_configured ? '统一渠道' : '未配置' })))
    ];

    // ---- 日志与归档 ----
    var logsPanel = [
      el('h2', { class: 'list-section-header', text: '日志与归档' }),
      el('div', { class: 'list' },
        formRow('set-log-rotate', '日志切割周期（小时）', '纯日志到期自动归档到 logs/archive/ 并开始新文件（1–168）', numberInput('set-log-rotate', s.log_rotate_hours, 1, 168)),
        formRow('set-log-keep', '归档保留份数', '历史归档超出后自动清理最旧的（1–100）', numberInput('set-log-keep', s.log_keep_files, 1, 100)),
        formRow('set-journal-keep-days', '步骤截图日志保留天数', '每一步截图日志按天数清理；0 表示不按天数清理，仅按次数保留最近 30 次（0–365）', numberInput('set-journal-keep-days', s.journal_retention_days, 0, 365))
      )
    ];

    // ---- Agent API ----
    var agentPanel = [el('div', { id: 'agent-keys-section' })];

    // ---- 免责声明（只读） ----
    var disclaimerPanel = [
      el('h2', { class: 'list-section-header', text: '免责声明与使用边界' }),
      el('div', { class: 'list disclaimer-body' },
        el('p', { class: 'disclaimer-lead', text: '本应用为个人开发的非官方第三方工具，与 Epic Games, Inc. 无任何隶属、合作、授权或背书关系。请在使用前完整阅读以下说明；继续使用即表示你已理解并自行承担相关风险。' }),
        el('ul', { class: 'disclaimer-list' },
          el('li', null, el('strong', { text: '非官方项目：' }), el('span', { text: 'Epic Games、Epic Games Store 及相关名称、商标、游戏素材归其各自权利人所有，本应用不主张任何相关权利。' })),
          el('li', null, el('strong', { text: '仅供个人学习与技术研究：' }), el('span', { text: '请勿用于商业代领、批量注册、账号交易、绕过风控或侵害平台及他人合法权益的用途。' })),
          el('li', null, el('strong', { text: '遵守服务条款与账号风险：' }), el('span', { text: '自动访问与领取可能不符合 Epic 服务条款或其他规则，存在账号被限制、暂停或封禁，以及领取失败、游戏或优惠失效等风险。请自行查阅并遵守 Epic 最新条款；如不同意或无法接受风险，请停止使用并改用官方客户端 / 商店手动领取。' })),
          el('li', null, el('strong', { text: '不破解或绕过验证：' }), el('span', { text: '不会破解、转发或自动提交验证码 / 人机校验；遇到验证会中断并通知，由用户在官方页面手动完成。' })),
          el('li', null, el('strong', { text: '无担保与责任限制：' }), el('span', { text: '软件按 AGPL-3.0-only「现状」提供，不附带任何明示或暗示担保；因使用或无法使用本应用产生的账号处罚、数据或资产损失、法律争议及第三方索赔等风险与损失由使用者自行承担，作者不承担责任（适用法律另有强制规定的除外）。' })),
          el('li', null, el('strong', { text: '登录态与隐私：' }), el('span', { text: '应用不收集 Epic 账号密码，仅复用本机浏览器登录态；请妥善保管 Cookie、临时 Key、Webhook 与邮件网关密钥，不要公开分享。' }))
        ),
        el('p', { class: 'disclaimer-muted', text: '完整声明见仓库 DISCLAIMER.md；第三方参考项目及许可证见 README「代码参考声明」。本项目按 AGPL-3.0-only 许可证发布。' })
      )
    ];

    var panels = { schedule: schedulePanel, claim: claimPanel, login: loginPanel, notify: notifyPanel, logs: logsPanel, agent: agentPanel, disclaimer: disclaimerPanel };

    var navButtons = categories.map(function (c) {
      var isActive = c.id === active;
      return el('button', {
        type: 'button', class: 'settings-nav-item' + (isActive ? ' is-active' : ''),
        dataset: { settingsCat: c.id }, 'aria-current': isActive ? 'page' : null,
        onclick: function () { setSettingsCat(c.id, true); }
      },
        el('span', { class: 'settings-nav-main' },
          el('span', { class: 'settings-nav-title', text: c.title }),
          el('span', { class: 'settings-nav-chevron', 'aria-hidden': 'true', text: '›' })),
        el('span', { class: 'settings-nav-sub', text: c.sub })
      );
    });

    var saveBtn = el('button', { type: 'button', class: 'btn btn--prominent btn--block', onclick: function () { saveSettings(saveBtn); } }, '保存设置');
    var panelNodes = Object.keys(panels).map(function (id) {
      return el('section', { class: 'settings-panel', dataset: { settingsCat: id }, hidden: id !== active, 'aria-label': id }, panels[id]);
    });

    var workbench = el('div', { class: 'settings-workbench' + (state.settingsDetailOpen ? ' is-detail' : ''), id: 'settings-workbench' },
      el('nav', { class: 'card settings-nav', 'aria-label': '设置分类' }, navButtons),
      el('div', { class: 'settings-detail' },
        el('button', { type: 'button', class: 'btn btn--plain btn--compact settings-back', onclick: function () { setSettingsCat(state.settingsCat, false); } }, '‹ 返回设置'),
        panelNodes,
        el('div', { class: 'form-actions settings-savebar', hidden: active === 'disclaimer' },
          saveBtn,
          el('p', { class: 'form-hint', text: '配置文件：' + (s.env_file || 'epic-claimer.env') + '。保存后立即生效，不需要重启应用。' }))
      )
    );

    setChildren(view, [workbench]);
    renderAgentKeysSection();
    if (state.disclaimerJump) {
      state.disclaimerJump = false;
      setSettingsCat(active, true);
    }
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
    daily_check_time: 'set-daily-check',
    reminder_count: 'set-reminder-count',
    reminder_interval_min: 'set-reminder-interval',
    retry_cooldown_min: 'set-retry',
    notify_cooldown_hours: 'set-notify-cooldown',
    heartbeat_interval_min: 'set-heartbeat-interval',
    claim_timeout: 'set-claim-timeout',
    page_timeout: 'set-page-timeout',
    library_cache_hours: 'set-library-cache',
    giveaway_update_hours: 'set-giveaway-update',
    log_rotate_hours: 'set-log-rotate',
    log_keep_files: 'set-log-keep',
    journal_retention_days: 'set-journal-keep-days',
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

  function setImportStatus(text, kind) {
    var node = $('#import-status');
    if (!node) return;
    node.textContent = text;
    node.className = 'import-status' + (kind ? ' is-' + kind : '');
  }

  function importCookies(btn) {
    var input = $('#set-cookie-file');
    var file = input && input.files && input.files[0];
    if (!file) {
      setImportStatus('请先选择 epic-cookies.json 文件（可用导出脚本生成）。', 'bad');
      toast('请先选择 epic-cookies.json 文件', 'bad');
      if (input) input.focus();
      return;
    }
    btn.disabled = true;
    setImportStatus('正在读取文件并向飞牛 Chrome 浏览器写入 Cookie，随后自动打开 Epic 账号页验证登录态（约 10–45 秒）…', 'busy');
    file.text().then(function (txt) {
      var data;
      try {
        data = JSON.parse(txt);
      } catch (e) {
        throw new Error('文件不是有效的 JSON，请用 scripts/export_epic_cookies.py 重新导出');
      }
      var cookies = Array.isArray(data) ? data : (data && data.cookies);
      if (!Array.isArray(cookies) || !cookies.length) {
        throw new Error('文件里没有 Cookie 数据，请确认已登录 Epic 后重新导出');
      }
      return api('session/import', { method: 'POST', body: { cookies: cookies } });
    }).then(function (res) {
      setImportStatus('导入成功：' + (res.message || '已登录 Epic') + '（写入 ' + (res.imported || 0) + ' 个 Cookie），现在可以回「免费」页点「立即领取」。', 'ok');
      toast('Epic 登录态已导入并验证成功', 'ok');
      loadTab('free', true);
      loadTab('notify', true);
    }).catch(function (err) {
      setImportStatus('导入失败：' + (err.message || '未知错误'), 'bad');
      toast(err.message || '导入失败', 'bad');
    }).then(function () {
      btn.disabled = false;
    });
  }

  function saveSettings(btn) {
    clearFieldErrors();
    var payload = {
      run_times: ($('#set-run-times') || {}).value || '',
      daily_check_time: ($('#set-daily-check') || {}).value || '',
      reminder_enabled: isOn('set-reminder-enabled'),
      reminder_count: readNumber('set-reminder-count'),
      reminder_interval_min: readNumber('set-reminder-interval'),
      retry_cooldown_min: readNumber('set-retry'),
      notify_cooldown_hours: readNumber('set-notify-cooldown'),
      heartbeat_interval_min: readNumber('set-heartbeat-interval'),
      claim_timeout: readNumber('set-claim-timeout'),
      page_timeout: readNumber('set-page-timeout'),
      library_cache_hours: readNumber('set-library-cache'),
      giveaway_update_hours: readNumber('set-giveaway-update'),
      log_rotate_hours: readNumber('set-log-rotate'),
      log_keep_files: readNumber('set-log-keep'),
      journal_retention_days: readNumber('set-journal-keep-days'),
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
    if (state.tab === 'logs') return; // 日志页有自己的 2 秒实时刷新，避免整页重绘打断阅读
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

  // ----- 启动 -----
  // 飞牛统一网关（Unix Socket）负责校验飞牛登录态，本应用不监听 TCP 端口、不需要访问令牌；
  // 飞牛桌面图标（Web 弹窗）与工具栏「独立页面」（新标签页）都走同一个 /app/epic-claimer 网关地址。
  var appStarted = false;
  function initApp() {
    if (appStarted) return;
    appStarted = true;
    state.embedded = isEmbedded();
    document.addEventListener('click', function (e) {
      var btn = e.target.closest ? e.target.closest('[data-tab]') : null;
      if (btn) switchTab(btn.dataset.tab, false);
    });
    var disclaimerMore = document.getElementById('disclaimer-more');
    if (disclaimerMore) disclaimerMore.addEventListener('click', function () {
      state.settingsCat = 'disclaimer';
      state.disclaimerJump = true;
      switchTab('settings');
    });
    window.addEventListener('hashchange', function () {
      var tab = tabFromHash();
      if (tab !== state.tab) switchTab(tab, true);
    });
    switchTab(tabFromHash(), true);
    if (state.tab !== 'free') loadTab('free', true); // 预取概览，供历史/通知页侧边栏和工具栏使用
    probeAccount(); // 进入页面先探测 Chrome 浏览器登录态；已登录且账号库缓存过期时顺带同步账号库
    setInterval(refreshSilently, REFRESH_MS);
    setInterval(tickCountdown, TICK_MS);
    // 日志页实时刷新：纯日志每 2 秒拉取最新 300 行；每一步截图日志每 2 秒刷新最近运行与步骤
    setInterval(function () {
      if (document.hidden || state.tab !== 'logs') return;
      refreshActiveLogs(false);
    }, 2000);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initApp);
  else initApp();
})();
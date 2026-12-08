/**
 * charts.js - IGV Dashboard 图表渲染模块
 * 版本: 随 app/version.py 统一管理（由 index.html 注入，勿在此硬编码）
 */

// ====== 1. 配置常量 ======
const CONFIG = {
  font: { label: 12, body: 14, title: 17 },
  colors: {
    primary: '#3b82f6', success: '#22c55e', warn: '#f59e0b',
    danger: '#ef4444', text: '#374151', muted: '#6b7280', bg: '#f8f9fa'
  },
  // 增强配色盘（渐变/重点-
  palette: {
    // 渐变色数组（用于 bar gradient-
    bar: ['#60a5fa', '#3b82f6', '#2563eb'],   // 蓝系
    bar2: ['#34d399', '#10b981', '#059669'], // 绿系
    bar3: ['#fbbf24', '#f59e0b', '#d97706'], // 黄系
    bar4: ['#f87171', '#ef4444', '#dc2626'], // 红系
    // 饼图/散点 调色-
    pie: ['#3b82f6', '#22c55e', '#f59e0b', '#ef4444', '#8b5cf6', '#ec4899', '#06b6d4', '#84cc16'],
  },
  chart: {
    grid: { left: 60, right: 20, top: 40, bottom: 30 },
    gridWide: { left: 70, right: 70, top: 40, bottom: 30 },
    tooltip: { trigger: 'axis', backgroundColor: 'rgba(255,255,255,0.96)', borderColor: '#e5e7eb', borderWidth: 1, boxShadow: '0 4px 12px rgba(0,0,0,0.1)', padding: [8, 12], textStyle: { color: '#1f2937', fontSize: 13 } },
    tooltipShadow: { trigger: 'axis', axisPointer: { type: 'shadow' }, backgroundColor: 'rgba(255,255,255,0.96)', borderColor: '#e5e7eb', borderWidth: 1, boxShadow: '0 4px 12px rgba(0,0,0,0.1)', padding: [8, 12], textStyle: { color: '#1f2937', fontSize: 13 } },
    label: { show: true, position: 'top', fontSize: 12, color: '#6b7280', distance: 8, backgroundColor: 'rgba(255,255,255,0.9)', padding: [2,6] },
    barMaxWidth: 50, barMaxWidthNarrow: 30
  },
  apiBase: '/igv/api'
};

// ====== 2. 工具函数 ======
async function fetchJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`HTTP ${r.status}: ${url}`);
  return r.json();
}

function tagClass(tp) {
  if (tp === '有人') return 'tag tag-you';
  if (tp === '无人') return 'tag tag-wu';
  return 'tag tag-total';
}

function fmtNum(v, d = 0) {
  if (typeof v === 'number') {
    if (d === 0) return String(Math.round(v));
    return v.toFixed(d);
  }
  return '-';
}

// ====== 3. 统一渲染函数 ======
function renderChart(el, chartData) {
  // 跳过空或非图表配置，防止 ECharts 崩溃
  if (!el || !chartData || typeof chartData !== 'object') return null;
  if (!chartData.series && !chartData.xAxis && !chartData.baseOption) return null;
  try {
    // 统一显示逻辑：顶部标签自动防重叠（密集类目下数字标签互相压盖时隐藏次要标签）
    if (Array.isArray(chartData.series)) {
      chartData.series = chartData.series.map(s => {
        if (s && s.label && s.label.show && s.label.position === 'top' && !s.labelLayout) {
          s.labelLayout = { hideOverlap: true };
        }
        return s;
      });
    }
    let chart = echarts.getInstanceByDom(el);
    // 防御性检查：确保实例健康（有 _zr 属性代表渲染器已初始化）
    if (chart && typeof chart.setOption === 'function' && chart._zr) {
      chart.setOption(chartData, { notMerge: true, lazyUpdate: false });
      return chart;
    }
    // 实例不存在或已损坏 → 强制重新初始化
    if (chart && typeof chart.dispose === 'function') {
      try { chart.dispose(); } catch (_) {}
    }
    chart = echarts.init(el);
    chart.setOption(chartData);
    return chart;
  } catch (err) {
    console.error('[renderChart] failed:', err);
    return null;
  }
}

function renderTable(tableId, data, options = {}) {
  // 支持两种调用方式：
  // 1. renderTable('id', {header, rows}, {keyMap, rowClassFn})
  // 2. renderTable('id', null, {header, rows, keyMap, rowClassFn})
  let header, rows, keyMap = {}, rowClassFn;
  if (data && data.header && data.rows) {
    header = data.header;
    rows = data.rows;
    keyMap = options.keyMap || {};
    rowClassFn = options.rowClassFn;
  } else {
    header = options.header;
    rows = options.rows;
    keyMap = options.keyMap || {};
    rowClassFn = options.rowClassFn;
  }
  const th = document.getElementById(tableId + '-head');
  const tb = document.getElementById(tableId + '-body');
  if (!th || !tb || !header || !rows) return;
  
  const displayHeader = header.map(h => h === '小箱' ? '小桥' : h === '大箱' ? '大桥' : h);
  // 表头与数据对齐：数值列（含合计行可能是字符串数字）表头同样右对齐
  const numericCol = header.map(h => {
    const key = keyMap[h] || h;
    return rows.some(r => {
      const v = r[key];
      return typeof v === 'number' || (typeof v === 'string' && v !== '' && !isNaN(Number(v)));
    });
  });
  th.innerHTML = '<tr>' + displayHeader.map((h, i) => `<th${numericCol[i] ? ' class="num"' : ''}>${h}</th>`).join('') + '</tr>';
  tb.innerHTML = rows.map(row => {
    const cls = rowClassFn ? rowClassFn(row) : '';
    const cells = header.map((h, i) => {
      const dh = displayHeader[i];
      const rawKey = keyMap[h] || h;
      const v = row[rawKey];
      if (dh === '类型' && v) return `<td><span class="${tagClass(v)}">${v}</span></td>`;
      const n = typeof v === 'number';
      const isBoxField = dh.includes('箱') || dh.includes('TEU') || dh.includes('记录') || dh.includes('船舶') || dh.includes('量') || dh === '记录数' || dh === '船舶数';
      const decimals = isBoxField ? 0 : 2;
      return `<td class="${n ? 'num' : ''}">${n ? fmtNum(v, decimals) : (v === undefined ? '-' : v)}</td>`;
    }).join('');
    return `<tr ${cls}>${cells}</tr>`;
  }).join('');
}

function renderKPI(containerId, kpis) {
  const c = document.getElementById(containerId);
  if (!c || !kpis) return;
  c.innerHTML = kpis.map(k => {
    const val = k.decimals !== undefined ? fmtNum(k.value, k.decimals) : (typeof k.value === 'number' ? fmtNum(k.value, 0) : k.value);
    return `<div class="kpi-card"><div class="kpi-label">${k.label}</div><div class="kpi-value" style="color:var(--${k.color})">${val}<span class="kpi-unit">${k.unit}</span></div></div>`;
  }).join('');
}

// ====== 4. Dashboard -======
class Dashboard {
  constructor() {
    this.data = {};
    this.charts = {};
    this.init();
  }

  init() {
    this.bindEvents();
    this.bindViewportHandlers();
    this.checkAutoLoad();
  }

  // 窗口缩放/打印时同步图表尺寸（图表随容器缩放，与表格保持一致）
  bindViewportHandlers() {
    let t = null;
    window.addEventListener('resize', () => {
      clearTimeout(t);
      t = setTimeout(() => this.resizeCharts(), 150); // 防抖
    });
    // 打印前按 A4 内容宽度重绘图表，保证打印完整且不跨页
    window.addEventListener('beforeprint', () => this.resizeCharts(698, 300));
    // 打印后恢复自适应（显式尺寸后需传 'auto' 才会重新测量容器）
    window.addEventListener('afterprint', () => this.resizeCharts('auto', 'auto'));
  }

  bindEvents() {
    document.addEventListener('DOMContentLoaded', () => {
      document.getElementById('filter-m2-truck')?.addEventListener('change', () => this.applyFilters());
      document.getElementById('filter-m2-qc')?.addEventListener('change', () => this.applyFilters());
      this.bindFileLoader();
    });
  }

  // 自动加载上次数据文件
  async checkAutoLoad() {
    try {
      const cfg = await fetchJSON(CONFIG.apiBase + '/config');
      if (cfg.last_data_path && cfg.auto_load !== false) {
        const inp = document.getElementById('file-path');
        if (inp) inp.value = cfg.last_data_path;
        // 尝试自动加载
        await this.loadFileByPath(cfg.last_data_path);
      } else {
        // 无配置则正常加载数据
        this.loadData();
      }
    } catch (err) {
      console.log('[AutoLoad] 无上次配置或加载失败:', err.message);
      this.loadData();
    }
  }

  async loadFileByPath(path) {
    const sta = document.getElementById('load-status');
    if (sta) {
      sta.textContent = '自动加载中...';
      sta.className = 'load-status';
    }
    try {
      const r = await fetch(CONFIG.apiBase + '/data/load_path', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ path })
      });
      const data = await r.json();
      if (data.status === 'ok' || data.success === true) {
        if (sta) { sta.textContent = `已加载 ${data.rows} 条记录`; sta.className = 'load-status ok'; }
        this.loadData();
      } else {
        if (sta) { sta.textContent = '错误: ' + (data.detail || data.message); sta.className = 'load-status error'; }
        this.loadData();
      }
    } catch (err) {
      console.error('[AutoLoad] 失败:', err);
      if (sta) { sta.textContent = '自动加载失败'; sta.className = 'load-status error'; }
      this.loadData();
    }
  }

  resizeCharts(width, height) {
    // 遍历 DOM 中所有图表容器（覆盖未注册到 this.charts 的图表）
    document.querySelectorAll('.chart-wrap').forEach(el => {
      const ch = echarts.getInstanceByDom(el);
      if (ch && !ch.isDisposed()) {
        ch.resize(width && height ? { width, height } : undefined);
      }
    });
  }

  createChart(id, el) {
    if (this.charts[id]) this.charts[id].dispose();
    this.charts[id] = null;
    return el;
  }

  setChart(id, chart) {
    this.charts[id] = chart;
  }

  async loadData() {
    if (this._loading) { console.log('[Dashboard] loadData already in progress, skip'); return; }
    this._loading = true;
    try {
      // 优先走聚合端点（1 个请求替代 24 个）；不可用时回退逐个请求
      let loadedViaBootstrap = false;
      try {
        const boot = await fetchJSON(CONFIG.apiBase + '/bootstrap');
        if (boot && boot.loaded) {
          this.data = boot.data;
          loadedViaBootstrap = true;
        } else {
          this.data = {};
        }
      } catch (bootErr) {
        console.warn('[Dashboard] bootstrap 不可用，回退逐个请求:', bootErr.message);
      }

      if (!loadedViaBootstrap) {
        const endpoints = [
          { key: 'm1', path: '/data' },
          { key: 'qcVol', path: '/m1/qc-volume' },
          { key: 'qcEff', path: '/m1/qc-efficiency' },
          { key: 'shipDist', path: '/m1/ship-dist' },
          { key: 'qcVolByTruck', path: '/m1/qc-volume-by-truck' },
          { key: 'qcEffByTruck', path: '/m1/qc-efficiency-by-truck' },
          { key: 'm2Overview', path: '/m2/overview' },
          { key: 'ships', path: '/ships' },
          { key: 'm3a', path: '/m3/module-a' },
          { key: 'm3b', path: '/m3/module-b' },
          { key: 'm3Ch', path: '/chart/m3-box' },
          { key: 'm3Overview', path: '/m3/overview' },
          { key: 'qcStats', path: '/qc-stats' },
          { key: 'daily', path: '/daily' },
          { key: 'm4Driver', path: '/m4/driver-comparison' },
          { key: 'm4Trend', path: '/m4/unmanned-trend' },
          { key: 'm4Overview', path: '/m4/overview' },
          { key: 'm5Summary', path: '/m5/summary' },
          { key: 'm5Overview', path: '/m5/overview' },
          { key: 'm2RouteOverview', path: '/m2/route-overview' },
          { key: 'm2RouteVol', path: '/m2/route-volume-chart' },
          { key: 'm2RouteEff', path: '/m2/route-efficiency-chart' },
          { key: 'm2RouteShare', path: '/m2/route-share-chart' },
          { key: 'm2RouteDetails', path: '/m2/route-details' },
        ];

        // 分模块降级：单个端点失败只丢该模块，不再整页报错
        const settled = await Promise.allSettled(
          endpoints.map(e => fetchJSON(CONFIG.apiBase + e.path).then(data => [e.key, data]))
        );
        const failed = settled.filter(s => s.status === 'rejected');
        if (failed.length) {
          console.warn('[Dashboard] 部分接口失败:',
            failed.map(f => f.reason && f.reason.message).join(' | '));
        }
        const ok = settled.filter(s => s.status === 'fulfilled').map(s => s.value);
        if (!ok.length) {
          throw new Error((failed[0] && failed[0].reason && failed[0].reason.message) || '全部接口请求失败');
        }
        this.data = Object.fromEntries(ok);
      }

      this.renderM1_KPI();
      this.renderM1_Charts();
      this.renderM2_Table();
      this.renderM3();
      this.renderM4D();
      this.renderM4E();
      this.renderM5_SUM();
      this.renderM5();
      this.renderM2Route();
    } catch (err) {
      console.error('[Dashboard] loadData failed:', err);
      document.querySelector('.main').innerHTML =
        `<div class="loading">加载失败: ${err.message}<br>请确-FastAPI 服务运行-127.0.0.1:8090</div>`;
    } finally {
      this._loading = false;
    }
  }

  renderM1_KPI() {
    const m1 = this.data.m1;
    if (!m1) return;
    renderKPI('kpi-m1', [
      { label: '总作业量', value: m1.total_volume || 0, unit: '自然箱', color: 'primary' },
      { label: '平均效率', value: m1.avg_efficiency || 0, unit: '箱/时', color: 'success', decimals: 2 },
      { label: '总作业净时', value: m1.total_net_time || 0, unit: '小时', color: 'warn', decimals: 2 },
      { label: '有效记录数', value: m1.record_count || 0, unit: '条', color: 'danger' }
    ]);
  }

  renderM1_Charts() {
    const { qcVol, qcEff, qcVolByTruck, qcEffByTruck } = this.data;

    const el1 = this.createChart('m1-qc-vol', document.getElementById('chart-m1-qc-vol'));
    if (el1 && qcVol) this.setChart('m1-qc-vol', renderChart(el1, qcVol));

    const el2 = this.createChart('m1-qc-eff', document.getElementById('chart-m1-qc-eff'));
    if (el2 && qcEff) this.setChart('m1-qc-eff', renderChart(el2, qcEff));

    const el4 = this.createChart('m1-qc-vol-truck', document.getElementById('chart-m1-qc-vol-truck'));
    if (el4 && qcVolByTruck) this.setChart('m1-qc-vol-truck', renderChart(el4, qcVolByTruck));

    const el5 = this.createChart('m1-qc-eff-truck', document.getElementById('chart-m1-qc-eff-truck'));
    if (el5 && qcEffByTruck) this.setChart('m1-qc-eff-truck', renderChart(el5, qcEffByTruck));
  }

  renderM2_Table() {
    // 渲染 M2 KPI
    const m2 = this.data.m2Overview;
    if (m2?.kpis) renderKPI('kpi-m2', m2.kpis);

    this.populateQcFilter();
    this.applyFilters();
  }

  // QC 筛选下拉从实际数据生成（不再硬编码 QC01-QC10）
  populateQcFilter() {
    const sel = document.getElementById('filter-m2-qc');
    if (!sel || sel.dataset.populated) return;
    const qcs = [...new Set((this.data.ships || []).map(r => r.qc))]
      .filter(Boolean).sort();
    if (!qcs.length) return;
    const current = sel.value;
    sel.innerHTML = '<option value="">全部岸桥</option>' +
      qcs.map(q => `<option value="${q}">${q}</option>`).join('');
    if (current && qcs.includes(current)) sel.value = current;
    sel.dataset.populated = '1';
  }

  applyFilters() {
    const tv = document.getElementById('filter-m2-truck')?.value || '';
    const qv = document.getElementById('filter-m2-qc')?.value || '';
    let rows = this.data.ships || [];
    if (tv) rows = rows.filter(r => r.truck_type === tv);
    if (qv) rows = rows.filter(r => r.qc === qv);

    document.getElementById('m2-count').textContent = rows.length;
    const tb = document.getElementById('tbl-m2-body');
    if (!tb) return;
    tb.innerHTML = rows.map(r =>
      `<tr><td><span class="tag">${r.qc}</span></td><td>${r.ship}</td><td>${r.trade_route}</td><td>${r.trade_type}</td><td class="num">${fmtNum(r.net_time, 2)}</td><td class="num">${fmtNum(r.volume, 0)}</td><td class="num">${fmtNum(r.bridge_eff, 2)}</td></tr>`
    ).join('');
  }

  renderM3() {
    const { m3a, m3b, m3Ch, m3Overview } = this.data;
    
    // 渲染 M3 KPI
    if (m3Overview?.kpis) renderKPI('kpi-m3', m3Overview.kpis);
    
    // M3-A: 整体作业情况
    if (m3a?.header && m3a?.rows) {
      const M3A_KEY = { "类型": "type", "标准箱": "std_box", "净时(h)": "net_time", "小箱": "vol_small", "大箱": "vol_big", "总箱": "volume", "小效": "eff_small", "大效": "eff_big", "效率": "efficiency", "记录": "record_count" };
      renderTable('tbl-m3-a', m3a, { keyMap: M3A_KEY, rowClassFn: r => `class="${tagClass(r.type).replace('tag ', '')}"` });
    }
    
    // M3-B: 装卸船情况
    if (m3b?.header && m3b?.rows) {
      const M3B_KEY = { "类型": "type", "卸船空": "卸船空", "卸船重": "卸船重", "装船空": "装船空", "装船重": "装船重" };
      renderTable('tbl-m3-b', m3b, { keyMap: M3B_KEY, rowClassFn: r => `class="${tagClass(r.type).replace('tag ', '')}"` });
    }

    // M3 图表
    const el = this.createChart('m3-box', document.getElementById('chart-m3-box'));
    if (el && m3Ch) this.setChart('m3-box', renderChart(el, m3Ch));
  }

  renderM4D() {
    const d = this.data.m4Driver;
    const m4 = this.data.m4Overview;
    
    // 渲染 M4 KPI
    if (m4?.kpis) renderKPI('kpi-m4', m4.kpis);
    
    const el = this.createChart('m4-driver', document.getElementById('chart-m4-driver'));
    if (el && d) this.setChart('m4-driver', renderChart(el, d));
  }

  renderM4E() {
    const td = this.data.m4Trend;
    
    // 渲染趋势图表（后端返回的是完整 ECharts 配置）
    const el = this.createChart('m4-trend', document.getElementById('chart-m4-trend'));
    if (el && td?.series) {
      this.setChart('m4-trend', renderChart(el, td));
    }
    
    // 渲染趋势表格（从 series 数据构建）
    const thead = document.getElementById('tbl-m4-trend-head');
    const tbody = document.getElementById('tbl-m4-trend-body');
    if (thead && tbody && td?.series) {
      // 从 series 中提取数据构建表格
      const dates = td.xAxis?.data || [];
      const hoursData = td.series.find(s => s.name === '作业时长(H)')?.data || [];
      const boxesData = td.series.find(s => s.name === '标准箱')?.data || [];
      
      thead.innerHTML = '<tr><th>日期</th><th class="num">作业时长(H)</th><th class="num">标准箱</th></tr>';
      tbody.innerHTML = dates.map((date, i) => {
        const nt = parseFloat(hoursData[i] || 0).toFixed(2);
        const vol = Math.round(boxesData[i] || 0);
        return `<tr><td>${date}</td><td class="num">${nt}</td><td class="num">${vol}</td></tr>`;
      }).join('');
    }
  }

  renderM5_SUM() {
    const m5s = this.data.m5Summary;
    const m5 = this.data.m5Overview;
    
    // 渲染 M5 KPI
    if (m5?.kpis) renderKPI('kpi-m5', m5.kpis);
    
    if (!m5s) return;
    
    // 总汇总
    const totalEl = document.getElementById('m5s-total');
    if (totalEl) {
      totalEl.innerHTML = `${m5s.total_volume || 0} <span style="font-size:12px;font-weight:500;opacity:0.7">自然箱</span> / ${m5s.total_teu || 0} <span style="font-size:12px;font-weight:500;opacity:0.7">TEU</span> / ${m5s.total_hours || 0} <span style="font-size:12px;font-weight:500;opacity:0.7">h</span>`;
    }
    
    // 大桥 (QC05-QC10)
    const bigEl = document.getElementById('m5s-big');
    if (bigEl) {
      bigEl.innerHTML = `<span class="label">大桥 (QC05-QC10)</span>  <span class="value">${m5s.big_volume || 0} 箱 / ${m5s.big_teu || 0} TEU / ${m5s.big_hours || 0} h / 效率 ${m5s.big_eff || 0} 箱/时</span>`;
    }
    
    // 小桥 (QC01-QC04)
    const smallEl = document.getElementById('m5s-small');
    if (smallEl) {
      smallEl.innerHTML = `<span class="label">小桥 (QC01-QC04)</span>  <span class="value">${m5s.small_volume || 0} 箱 / ${m5s.small_teu || 0} TEU / ${m5s.small_hours || 0} h / 效率 ${m5s.small_eff || 0} 箱/时</span>`;
    }
  }

  renderM5() {
    const daily = this.data.daily;
    const tb = document.getElementById('tbl-m5-body');
    if (!tb || !daily) return;
    tb.innerHTML = daily.map(r =>
      `<tr><td><b>${r.date}</b></td><td class="num">${fmtNum(r.total_volume, 0)}</td><td class="num">${fmtNum(r.total_net_time, 2)}</td><td class="num"><b>${fmtNum(r.avg_efficiency, 2)}</b></td><td class="num">${r.ship_count}</td><td class="num">${r.record_count}</td></tr>`
    ).join('');
  }


  renderM2Route() {
    const { m2RouteOverview, m2RouteVol, m2RouteEff, m2RouteShare, m2RouteDetails } = this.data;

    // KPI
    if (m2RouteOverview?.kpis) renderKPI('kpi-m2-route', m2RouteOverview.kpis);

    // M2-R1 作业量对比
    const el1 = document.getElementById('chart-m2-route-vol');
    if (el1 && m2RouteVol) renderChart(el1, m2RouteVol);

    // M2-R2 效率对比
    const el2 = document.getElementById('chart-m2-route-eff');
    if (el2 && m2RouteEff) renderChart(el2, m2RouteEff);

    // M2-R3 占比堆叠
    const el3 = document.getElementById('chart-m2-route-share');
    if (el3 && m2RouteShare) renderChart(el3, m2RouteShare);

    // M2-RT 明细表
    if (m2RouteDetails?.header && m2RouteDetails?.rows) {
      const ROUTE_KEY = {
        "航线名称": "航线名称",
        "有人作业量": "有人作业量",
        "无人作业量": "无人作业量",
        "合计作业量": "合计作业量",
        "有人效率": "有人效率",
        "无人效率": "无人效率",
        "效率差": "效率差",
        "记录数": "记录数"
      };
      renderTable('tbl-m2-route', m2RouteDetails, { keyMap: ROUTE_KEY });
    }
  }

  bindFileLoader() {
    const btnLoad = document.getElementById('btn-load');
    const inp = document.getElementById('file-path');
    const chooser = document.getElementById('file-chooser');
    const sta = document.getElementById('load-status');

    const doLoad = () => {
      const file = chooser?.files[0];
      if (file) {
        const fd = new FormData();
        fd.append('file', file);
        if (sta) { sta.textContent = '加载中...'; sta.className = 'load-status'; }
        fetch(CONFIG.apiBase + '/data/load', { method: 'POST', body: fd })
          .then(r => r.json())
          .then(data => {
            if (data.status === 'ok' || data.success === true) {
              if (sta) { sta.textContent = `已加载 ${data.rows} 条记录`; sta.className = 'load-status ok'; }
              if (inp) inp.value = file.name;
              this.loadData();
            } else {
              if (sta) { sta.textContent = '错误: ' + (data.detail || data.message); sta.className = 'load-status error'; }
            }
          })
          .catch(err => {
            if (sta) { sta.textContent = '-' + err.message; sta.className = 'load-status error'; }
          });
      } else {
        const path = inp?.value.trim();
        if (!path) {
          if (sta) { sta.textContent = '请选择文件或输入路径'; sta.className = 'load-status error'; }
          return;
        }
        if (sta) { sta.textContent = '加载中...'; sta.className = 'load-status'; }
        fetch(CONFIG.apiBase + '/data/load_path', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ path })
        })
          .then(r => r.json())
          .then(data => {
            if (data.status === 'ok' || data.success === true) {
              if (sta) { sta.textContent = `已加载 ${data.rows} 条记录`; sta.className = 'load-status ok'; }
              this.loadData();
            } else {
              if (sta) { sta.textContent = '错误: ' + (data.detail || data.message); sta.className = 'load-status error'; }
            }
          })
          .catch(err => {
            if (sta) { sta.textContent = '-' + err.message; sta.className = 'load-status error'; }
          });
      }
    };

    chooser?.addEventListener('change', () => {
      const f = chooser.files[0];
      if (f && inp) {
        inp.value = f.name;
        // 自动触发加载，无需再点"加载"按钮
        doLoad();
      }
    });
    btnLoad?.addEventListener('click', doLoad);
    inp?.addEventListener('keydown', e => { if (e.key === 'Enter') doLoad(); });
  }
}

// ====== 5. 入口 ======
const dashboard = new Dashboard();

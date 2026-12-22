const $ = (s) => document.querySelector(s),
  v = $("#view"),
  modal = $("#modal"),
  msg = $("#msg"),
  esc = (x) =>
    String(x ?? "").replace(/[&<>"']/g, (c) => "&#" + c.charCodeAt(0) + ";"),
  pretty = (x) => esc(JSON.stringify(x, null, 2)),
  short = (x) => esc(x?.slice(0, 8)),
  date = (x) => new Date(x * 1000).toLocaleString(),
  labels = ["自动化实验", "实验方案", "数据管理", "结果分析", "运行监控"],
  types =
    "download check preprocess split normalize plan init load train save evaluate collect statistics report export".split(
      " ",
    ),
  names =
    "下载原始数据 完整性检查 预处理 试次划分 归一化 事件计划 初始化模型 加载检查点 累计训练 保存检查点 独立评价 结果整理 配对统计 生成报告 导出评价".split(
      " ",
    );
let state,
  page = 0,
  token = sessionStorage.eegToken || "",
  flow = {
    name: "T 验证 · 模拟短流程",
    subjects: [1],
    groups: ["A0"],
    seeds: [42],
    options: { synthetic: true, steps: 20 },
    modules: [
      { type: "init" },
      { type: "train", target: 4 },
      { type: "evaluate" },
    ],
  },
  spec = {
    name: "阶段比较",
    group: "group",
    x: "step",
    y: "rmse_V",
    chart: "line",
    filter: {},
  },
  tasks = [],
  batch = null;
const all = (k) => state.objects.filter((x) => x.kind == k),
  get = (id) => state.objects.find((x) => x.id == id),
  btn = (a, t, id = "", cl = "") =>
    `<button class="${cl}" data-a="${a}" data-id="${esc(id)}">${esc(t)}</button>`,
  opts = (xs, val) =>
    xs
      .map((x) => `<option ${x == val ? "selected" : ""}>${esc(x)}</option>`)
      .join(""),
  choices = (xs, val) =>
    '<option value="">全部 / 未指定</option>' +
    xs
      .map(
        (x) =>
          `<option value="${x.id}" ${x.id == val ? "selected" : ""}>${esc(x.name || x.spec?.name || x.kind)} · ${short(x.id)} ${x.step != null ? " / " + x.step + " 步" : ""}</option>`,
      )
      .join(""),
  table = (heads, rows) =>
    `<table><tr>${heads
      .split(" ")
      .map((x) => "<th>" + esc(x) + "</th>")
      .join(
        "",
      )}</tr>${rows.map((r) => "<tr>" + r.map((x) => "<td>" + x + "</td>").join("") + "</tr>").join("")}</table>` +
    (rows.length ? "" : "<p>尚无记录</p>"),
  panel = (title, body) => `<section><h2>${esc(title)}</h2>${body}</section>`;
function show(body) {
  $("article").innerHTML = body;
  if (!modal.open) modal.showModal();
}
async function api(op, data = {}) {
  let r = await fetch("/api/studio", {
      method: "POST",
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ op, ...data }),
    }),
    x = await r.json();
  if (r.status === 401) {
    v.innerHTML = panel(
      "连接本地实验库",
      '<input id="token" type="password" placeholder="终端显示的访问令牌">' +
        btn("login", "连接"),
    );
    throw Error("请填写访问令牌");
  }
  if (!r.ok) throw Error(x.error);
  return x;
}
function error(e) {
  msg.textContent = e.message;
  if (modal.open) modal.close();
}
async function go(n) {
  page = +n;
  modal.close();
  msg.textContent = "";
  $("h1").textContent = labels[page];
  $("nav").innerHTML = labels
    .map((l, i) => btn("nav", l, i, i === page ? "on" : ""))
    .join("");
  state = await api("state");
  $("#context").textContent =
    "ABOUT EEG   /   " +
    state.env.device.toUpperCase() +
    "   /   " +
    all("run").length +
    " RUNS";
  [editor, protocol, library, analysis, monitor][page]();
}
function reference(g) {
  let n = Number(flow.options.steps || 1000),
    p = [1, 0.75, 0.5, 0.25][+g[1]];
  const round = (x) =>
    x % 1 === 0.5 && Math.floor(x) % 2 === 0 ? Math.floor(x) : Math.round(x);
  return g.includes("extra")
    ? n + round((n * (1 - p)) / p)
    : g.includes("exposure")
      ? round(n * p)
      : n;
}
function editor() {
  v.innerHTML = `<div class="grid"><div>${panel("01　任务矩阵", `<input id="name" value="${esc(flow.name)}"><p>受试者编号 / 实验组 / 种子，逗号分隔</p>${["subjects", "groups", "seeds"].map((k) => `<div class="row"><label>${k}</label><input id="${k}" value="${esc(flow[k])}"></div>`).join("")}<small>${state.groups.join(" · ")}</small><p>训练配置 JSON · steps 为基础计划长度</p><textarea id="options" rows="7">${pretty(flow.options)}</textarea>${btn("apply", "更新范围")}<p>${flow.options.synthetic ? "模拟 EEG · 仅工程验证" : "真实 EEG · T 开发 / E 正式终点"} · ${Object.keys(flow.options).length ? "自定义配置，请核对协议" : "RQ1 默认配置"}</p>`)}
${panel("工作流版本", `<select id="history">${choices(all("workflow").reverse())}</select><div class="row">${btn("restore", "载入")}${btn("template", "保存新版本")}</div>`)}</div>
<div>${panel("02　执行顺序", `<div class="row"><select id="add">${opts(names)}</select>${btn("add", "＋ 添加模块")}${btn("preview", "预览与执行", "", "primary")}</div><small>数据、划分、归一化与计划依赖自动补齐。E 禁止用于选择模型。</small>`)}<div id="steps"></div></div></div>`;
  steps();
}
function sync() {
  flow.name = $("#name").value;
  for (let k of ["subjects", "seeds", "groups"])
    flow[k] = $("#" + k)
      .value.split(",")
      .map((x) => (k == "groups" ? x.trim() : Number(x)));
  flow.options = JSON.parse($("#options").value);
}
function steps() {
  let done = 0,
    ref = Math.min(...flow.groups.map(reference));
  $("#steps").innerHTML = flow.modules
    .map((m, i) => {
      let k = m.type,
        enabled = m.enabled !== false,
        body = "";
      if (enabled && k == "init") done = 0;
      if (k == "load") {
        if (enabled) done = get(m.checkpoint)?.step || 0;
        body = `<select data-k="checkpoint">${choices(all("checkpoint"), m.checkpoint)}</select><select data-k="mode">${opts(["continue", "branch", "evaluate"], m.mode)}</select>`;
      }
      if (k == "train") {
        let target = Number(m.target ?? ref);
        m.target = target;
        body = `<div>已完成 ${done}　新增 ${target - done}　参考 ${ref} 步</div><input type="range" aria-label="累计目标" min="0" max="${ref}" value="${target}" data-min="${done}"><div class="row">累计目标 <input type="number" data-k="target" min="${done}" max="${ref}" value="${target}"> 每隔 <input type="number" data-k="interval" min="0" value="${esc(m.interval || 0)}"> 步保存（0 关闭）</div>`;
        if (enabled) done = target;
      }
      if (k == "evaluate")
        body =
          [
            ["method", "random25", "outside14"],
            ["split", "validation", "test"],
            ["storage", "stats", "sample", "full"],
          ]
            .map(
              ([key, ...xs]) =>
                `<select data-k="${key}">${opts(xs, m[key])}</select>`,
            )
            .join("") +
          "<p>Random25 内含两个区域。Outside14 是独立重建任务。</p>";
      if (["split", "plan", "normalize", "preprocess"].includes(k))
        body = `<label><input type="checkbox" data-k="force" ${m.force ? "checked" : ""}> 强制重算</label>`;
      if (k == "report")
        body = `<input data-k="notes" placeholder="研究解释" value="${esc(m.notes)}">`;
      return `<details data-i="${i}" class="${enabled ? "" : "off"}" ${body ? "open" : ""}><summary><span>${["↑", "↓", "复制", enabled ? "禁用" : "启用", "删除"].map((t) => btn("edit", t, i)).join("")}</span><b>${String(i + 1).padStart(2, "0")}</b>${names[types.indexOf(k)]}</summary>${body || "使用当前任务矩阵与上游产物"}</details>`;
    })
    .join("");
  document.querySelectorAll("[type=range]").forEach((r) => {
    let box = r.closest("details"),
      num = box.querySelector("[data-k=target]"),
      m = flow.modules[+box.dataset.i];
    function paint() {
      r.style.background = `linear-gradient(to right,#adb7bc ${(100 * r.dataset.min) / r.max}%,#158676 ${(100 * r.dataset.min) / r.max}% ${(100 * r.value) / r.max}%,#edf0f1 ${(100 * r.value) / r.max}%)`;
    }
    paint();
    r.oninput = num.oninput = (e) => {
      let t = Math.max(+r.dataset.min, Math.min(+r.max, +e.target.value));
      m.target = t;
      r.value = t;
      if (e.target === r) num.value = t;
      paint();
      box.querySelector("div").textContent =
        `已完成 ${r.dataset.min}　新增 ${t - r.dataset.min}　参考 ${r.max} 步`;
    };
    r.onchange = steps;
  });
}
document.onchange = (e) => {
  let t = e.target,
    k = t.dataset.k;
  if (k) {
    let i = t.closest("details").dataset.i;
    if (k != "target")
      flow.modules[i][k] =
        t.type == "checkbox"
          ? t.checked
          : t.type == "number"
            ? +t.value
            : t.value;
    steps();
  }
};
function openRun(id, mode) {
  let cp = get(id),
    c = get(cp.run).config,
    options = {};
  for (let k of "steps dim layers patch_size model_version lr weight_decay split_seed time stride batch_size synthetic".split(
    " ",
  ))
    options[k] = c[k];
  flow = {
    name: mode + " · " + short(id),
    subjects: [c.subject],
    groups: [c.group],
    seeds: [c.seed],
    options,
    modules: [
      { type: "load", checkpoint: id, mode },
      mode == "evaluate"
        ? { type: "evaluate" }
        : { type: "train", target: referenceFor(c) },
    ],
  };
  go(0).catch(error);
}
function referenceFor(c) {
  let old = flow;
  flow = { options: c };
  let n = reference(c.group);
  flow = old;
  return n;
}
function protocol() {
  v.innerHTML =
    panel(
      "按创建时间关联首个合规实例",
      `<select id="protocol">${choices(all("protocol"))}</select> ${btn("tasks", "加载清单")}<p>校内草案采用 A0、A2、A2_exposure × 42、43，尚未正式锁定。选择方案不会限制自由工作流。</p>`,
    ) + '<div id="list"></div>';
}
function folderPath(x) {
  return (x.folder ? folderPath(get(x.folder)) + " / " : "") + x.name;
}
function library() {
  v.innerHTML =
    panel(
      "实验实例库",
      `<div class="row"><select id="folder">${choices(all("folder").map((x) => ({ ...x, name: folderPath(x) })))}</select>${btn("folder", "新建子目录")}${btn("rename", "重命名目录")}<select id="destination">${choices(all("folder").map((x) => ({ ...x, name: folderPath(x) })))}</select>${btn("move", "移动所选至此")}</div><div class="row"><input id="search" placeholder="名称、标签、组、配置"><select id="sort">${opts(["created", "subject", "group", "seed", "step", "name"])}</select><label><input id="archive" type="checkbox"> 已归档</label></div><div id="runs"></div>`,
    ) +
    panel(
      "存储占用 · 字节（元数据为估算）",
      "<pre>" + pretty(state.storage) + "</pre>",
    ) +
    panel(
      "公共资产与实验文件",
      table(
        ["类别", "ID", "字节", "操作"].join(" "),
        state.objects
          .filter((x) => x.sha)
          .map((x) => [
            x.stage || x.kind,
            short(x.id),
            x.size,
            btn("detail", "来源", x.id) +
              btn("blob", "下载", x.id) +
              (["artifact", "checkpoint"].includes(x.kind)
                ? btn("delete", "清理", x.id)
                : ""),
          ]),
      ),
    );
  function render() {
    let k = $("#sort").value,
      f = $("#folder").value;
    $("#runs").innerHTML = table(
      "选择 名称 数据 组 种子 步数 分类 操作",
      all("run")
        .filter(
          (r) =>
            (!f || r.folder == f) &&
            !!r.archived == $("#archive").checked &&
            JSON.stringify(r)
              .toLowerCase()
              .includes($("#search").value.toLowerCase()),
        )
        .sort((a, b) =>
          String(a.config[k] ?? a[k]).localeCompare(
            String(b.config[k] ?? b[k]),
            "zh",
            { numeric: true },
          ),
        )
        .map((r) => [
          `<input type="checkbox" name="run" value="${r.id}">`,
          esc(r.name),
          r.config.synthetic ? "模拟" : "S" + r.config.subject,
          r.config.group,
          r.config.seed,
          r.step,
          esc(get(r.folder)?.name),
          btn("run", "详情", r.id) + btn("meta", "编辑", r.id),
        ]),
    );
  }
  for (let k of ["folder", "sort", "archive", "search"])
    $("#" + k).oninput = render;
  render();
}
function analysis() {
  v.innerHTML = `<div class="grid"><div>${panel("分析规则 · JSON", `<select id="versions">${choices(all("analysis").reverse())}</select>${btn("restoreA", "恢复")}<textarea rows="15" id="spec">${pretty(spec)}</textarea><p>filter 可设置 subject、seed、group、folder、step、split、method、run、model_version、version、tags 等。空选按动态规则执行。</p><select id="filterP">${choices(all("protocol"), spec.protocol)}</select><div class="row">${btn("analyze", "保存并分析", "", "primary")}${btn("formal", "完整 RQ1 推断")}</div>`)}</div><div>${panel(
    "选择评价记录",
    table(
      "选择 数据 组 步数 方法 RMSE(V) 来源",
      all("evaluation").map((e) => {
        let c = get(e.run).config;
        return [
          `<input type="checkbox" name="evaluation" value="${e.id}" ${spec.ids?.includes(e.id) ? "checked" : ""}>`,
          c.synthetic ? "模拟" : "S" + c.subject,
          c.group,
          e.step,
          e.split + " / " + e.method,
          e.overall.rmse_V.toPrecision(5),
          btn("detail", "评价", e.id) +
            (e.wave ? btn("wave", "波形", e.wave) : ""),
        ];
      }),
    ),
  )}${panel(
    "分析快照与研究报告",
    all("analysis")
      .concat(all("report"))
      .reverse()
      .map(
        (x) =>
          `<div class="row">${esc(x.spec.name || x.kind)} v${x.version} · ${short(x.id)} ${btn("detail", "记录", x.id)}${x.kind == "analysis" ? btn("chart", "图表", x.id) + btn("report", "生成报告", x.id) : btn("revise", "新版本", x.id) + btn("html", "导出 HTML", x.id)}</div>`,
      )
      .join(""),
  )}</div></div>`;
}
function plot(traces, title, x, y) {
  return Plotly.newPlot(
    "plot",
    traces,
    {
      title: { text: esc(title) },
      xaxis: { title: { text: esc(x) } },
      yaxis: { title: { text: esc(y) } },
      margin: { t: 75, b: 70 },
    },
    { responsive: true },
  );
}
async function chart(a) {
  let { x = "step", y = "rmse_V", chart = "line", group = "group" } = a.spec;
  let buckets = {};
  for (let r of a.rows) {
    let k = [
      r.synthetic ? "模拟" : "S" + r.subject,
      r.method,
      r.split,
      r[group],
    ].join(" / ");
    (buckets[k] ??= []).push(r);
  }
  let traces = Object.entries(buckets).map(([name, rows]) => {
    let ys = rows.map((r) => r[y]);
    return {
      name: esc(name),
      x: rows.map((r) => r[x]),
      y: ys,
      type: ["line", "scatter"].includes(chart) ? "scatter" : chart,
      mode: chart == "line" ? "lines+markers" : "markers",
      text: rows.map((r) => short(r.evaluation)),
    };
  });
  if (chart == "electrodes") {
    if (a.rows.length !== 1) throw Error("电极分布图请仅选一条评价");
    let pos = await api("positions"),
      channels = Object.keys(pos);
    traces = [
      {
        type: "scatter",
        mode: "markers+text",
        text: channels,
        textposition: "top center",
        x: channels.map((k) => pos[k][0]),
        y: channels.map((k) => pos[k][1]),
        marker: {
          size: 18,
          color: channels.map((k) => a.rows[0][k]),
          showscale: true,
          colorbar: { title: { text: "RMSE (V)" } },
        },
      },
    ];
    x = "标准模板 X (m)";
    y = "标准模板 Y (m)，非实测定位";
  }
  if (chart == "heatmap")
    traces = [
      {
        type: "heatmap",
        z: a.rows.map((r) =>
          Object.keys(get(r.evaluation).overall.electrodes).map((c) => r[c]),
        ),
        x: Object.keys(get(a.ids[0]).overall.electrodes),
        y: a.ids.map(short),
      },
    ];
  if (chart == "pairs")
    traces = Object.entries(a.pairs).map(([name, d]) => ({
      name,
      x: Object.keys(d),
      y: Object.values(d),
      type: "bar",
    }));
  if (chart == "error")
    traces = traces.map((t) => {
      let mean = t.y.reduce((s, y) => s + y, 0) / t.y.length;
      return {
        type: "scatter",
        name: t.name,
        x: [t.name],
        y: [mean],
        error_y: {
          type: "data",
          array: [
            Math.sqrt(
              t.y.reduce((s, y) => s + (y - mean) ** 2, 0) / t.y.length,
            ),
          ],
        },
      };
    });
  let results = table(
    "评价 来源 组 种子 步数 任务 RMSE(V) Inside8(V) Outside14(V)",
    a.rows.map((r) => [
      short(r.evaluation),
      r.synthetic ? "模拟" : "S" + r.subject,
      r.group,
      r.seed,
      r.step,
      r.split + " / " + r.method,
      r.rmse_V,
      r.inside8 ?? "—",
      r.outside14 ?? "—",
    ]),
  );
  show(
    `<h2>${esc(a.spec.name)} · ${short(a.id)}</h2><div id="plot"></div>${btn("detail", "数据与统计", a.id)}<p>chart 支持 line、bar、scatter、box、error（记录间标准差）、heatmap（各电极 V）、electrodes（标准 10-05 模板）、pairs（配对差 V）。图表工具栏可导出 PNG。</p>${results}`,
  );
  await plot(
    traces,
    "评价记录 n=" + a.rows.length + " · 非独立受试者数",
    chart == "heatmap" ? "电极" : x,
    chart == "pairs" ? "Δ RMSE (V)" : y,
  );
}
function monitor() {
  let h = state.hardware;
  v.innerHTML =
    panel(
      "本机资源",
      `CPU ${h.cpu ?? "—"}%　内存 ${h.ram ?? "—"}%　GPU ${h.gpu ?? "—"}%　显存 ${h.cuda_bytes ?? "—"} B　可用磁盘 ${(h.free / 2 ** 30).toFixed(1)} GiB`,
    ) +
      all("execution")
        .reverse()
        .map((e) => {
          let j = e.current,
            c = j?.config,
            l = state.last[e.id],
            m = j?.modules[e.cursor],
            elapsed = (e.ended || Date.now() / 1000) - (e.started || e.created),
            eta = l && m?.target ? (m.target - l.step) * l.average : null;
          return panel(
            (get(e.workflow)?.spec.name || "工作流") +
              " · " +
              short(e.id) +
              " / " +
              e.status,
            `<progress max="${e.total}" value="${e.task}"></progress><p>完成 ${e.task}/${e.total}　${c ? (c.synthetic ? "模拟" : "S" + c.subject) + " / " + c.group + " / " + c.seed : ""}　${m?.type || ""}　${elapsed.toFixed(1)} s</p>${l ? `步数 ${l.step} / ${m?.target ?? "—"}　Loss ${l.loss.toFixed(6)}　平均步耗时 ${l.average.toFixed(4)} s　预计剩余 ${eta?.toFixed(1) ?? "—"} s` : ""}<div class="row">${(e.status == "running" ? ["paused", "save", "cancelled"] : e.status == "queued" ? ["cancelled"] : ["failed", "paused", "interrupted"].includes(e.status) ? ["resume"] : []).map((k) => btn(k, { paused: "暂停", resume: "恢复 / 重试", save: "请求保存", cancelled: "取消" }[k], e.id)).join("")}${btn("detail", "执行历史", e.id)}</div>${esc(e.error)}<details><summary>模块日志</summary>${table(
              "模块 状态 耗时(s) 记录",
              all("module")
                .filter((a) => a.execution == e.id)
                .map((a) => [
                  a.module,
                  a.status,
                  a.seconds?.toFixed(3) ?? "—",
                  btn("detail", "缓存与产物", a.id),
                ]),
            )}</details>`,
          );
        })
        .join("") || "暂无任务";
}
function download(blob, name) {
  let a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
let snapshot,
  confirmed = false;
const checked = (name) =>
  Array.from(
    document.querySelectorAll("input[name=" + name + "]:checked"),
    (x) => x.value,
  );
async function action(a, id, t) {
  msg.textContent = "";
  if (a == "login") {
    sessionStorage.eegToken = token = $("#token").value;
    return go(0);
  }
  if (a == "nav") {
    if (page === 0 && $("#options")) sync();
    return go(id);
  }
  if (a == "detail") {
    snapshot = await api("detail", { id });
    return show(
      btn("json", "导出 JSON") + "<pre>" + pretty(snapshot) + "</pre>",
    );
  }
  if (a == "json")
    return download(
      new Blob([JSON.stringify(snapshot, null, 2)]),
      snapshot.record.id + ".json",
    );
  if (a == "blob") {
    let r = await fetch("/api/blob?id=" + id, {
      headers: { Authorization: "Bearer " + token },
    });
    if (!r.ok) throw Error("文件不可用");
    return download(await r.blob(), id);
  }
  if (a == "run") {
    let r = get(id),
      loss = await api("loss", { id }),
      modules = all("module").filter((x) => x.run == id);
    show(
      `<h2>${esc(r.name)} · ${short(id)}</h2>${btn("detail", "配置与来源", id) + btn("retention", "保留策略", id)}<div id="plot"></div>${table(
        "检查点 步数 时间 操作",
        all("checkpoint")
          .filter((x) => x.run == id)
          .map((x) => [
            short(x.id),
            x.step,
            date(x.created),
            btn("evaluate", "评价", x.id) +
              btn("branch", "分支", x.id) +
              (x.id == r.latest ? btn("continue", "继续", x.id) : ""),
          ]),
      )}${table(
        "评价 阶段 方法 RMSE(V)",
        all("evaluation")
          .filter((x) => x.run == id)
          .map((e) => [
            btn("detail", short(e.id), e.id),
            e.step,
            e.method,
            e.overall.rmse_V,
          ]),
      )}<p>训练 / 评价 (s) ${["train", "evaluate"]
        .map((k) =>
          modules
            .filter((m) => m.module == k)
            .reduce((s, m) => s + (m.seconds || 0), 0)
            .toFixed(2),
        )
        .join(
          " / ",
        )}</p>${modules.map((m) => btn("detail", m.module + " · " + m.status, m.id)).join("")}`,
    );
    return plot(
      [{ x: loss.map((x) => x.step), y: loss.map((x) => x.loss) }],
      "训练损失",
      "累计步数",
      "标准化 MSE",
    );
  }
  if (["continue", "branch", "evaluate"].includes(a)) return openRun(id, a);
  if (a == "wave") {
    let channel = Number(prompt("电极序号 0–21", "0")),
      z = await api("wave", { id, channel });
    show('<div id="plot"></div>');
    return plot(
      z.slice(0, 2).map((y, i) => ({
        name: i ? "模型输出" : "原始信号",
        y,
        x: y.map((_, n) => n * 4),
      })),
      "电极 " + channel + " · " + (z[2][0] ? "遮蔽" : "可见"),
      "时间 (ms)",
      "V",
    );
  }
  if (page === 0) {
    sync();
    if (a == "apply") return editor();
    if (a == "add") {
      let type = types[$("#add").selectedIndex];
      flow.modules.push(type == "load" ? { type, mode: "continue" } : { type });
      return steps();
    }
    if (a == "edit") {
      let i = +id,
        m = flow.modules[i];
      if (t == "删除") flow.modules.splice(i, 1);
      else if (t == "复制") flow.modules.splice(i, 0, structuredClone(m));
      else if (["↑", "↓"].includes(t)) {
        let j = i + (t == "↑" ? -1 : 1);
        if (flow.modules[j])
          [flow.modules[i], flow.modules[j]] = [flow.modules[j], m];
      } else m.enabled = m.enabled === false;
      return steps();
    }
    if (a == "template") {
      flow.previous = (
        await api("template", { id: flow.previous, spec: flow })
      ).id;
      return go(0);
    }
    if (a == "restore") {
      let x = get($("#history").value);
      flow = { ...structuredClone(x.spec), previous: x.id };
      return editor();
    }
    if (a == "preview") {
      confirmed =
        flow.modules.some((m) => m.split == "test") &&
        confirm("确认按锁定方案使用最终 E 集，严禁用于调参或模型选择。");
      let p = await api("preview", { spec: flow, confirm: confirmed });
      return show(
        `<h2>执行预览 · ${p.length} 项</h2>${btn("enqueue", "确认加入队列", "", "primary")}<pre>${pretty(p)}</pre>`,
      );
    }
    if (a == "enqueue") {
      if (!confirm("确认执行这些任务及可能的下载、计算与存储开销？")) return;
      await api("enqueue", { spec: flow, confirm: confirmed });
      return go(4);
    }
  }
  if (a == "tasks") {
    let protocolId = $("#protocol").value;
    tasks = await api("tasks", { id: protocolId });
    batch = { id: protocolId };
    $("#protocol").onchange = () => ($("#list").innerHTML = "");
    let n = tasks.filter((x) => !x.missing.length).length;
    $("#list").innerHTML = panel(
      "完成 " + n + " / " + tasks.length,
      `<progress max="${tasks.length}" value="${n}"></progress>${btn("batch_preview", "预览勾选的剩余任务")}` +
        table(
          "选择 受试者 组 种子 步数 状态 实例 评价 操作",
          tasks.map((x, i) => [
            x.missing.length && x.status != "需要人工确认"
              ? `<input type=checkbox name=task value="${i}">`
              : "—",
            "S" + x.subject,
            x.group,
            x.seed,
            x.step + "/" + x.target,
            x.status,
            x.run ? btn("run", short(x.run), x.run) : "—",
            "缺少 " +
              x.missing.join(", ") +
              Object.entries(x.done)
                .map(([k, id]) => btn("detail", k, id))
                .join(""),
            x.missing.length ? btn("remaining", "生成剩余流程", i) : "—",
          ]),
        ),
    );
    return;
  }
  if (a == "batch_preview") {
    batch.workflows = checked("task").map((i) => tasks[i].workflow);
    if (!batch.workflows.length) throw Error("请勾选任务");
    if (!confirm("包含正式终点评价。确认不会使用 E 结果做模型选择？")) return;
    batch.confirm = true;
    let jobs = await api(a, batch);
    return show(
      btn("batch", "确认提交 " + jobs.length + " 项") +
        "<pre>" +
        pretty(jobs) +
        "</pre>",
    );
  }
  if (a == "batch") {
    if (!confirm("这将启动正式计算，请再次确认资源和协议。")) return;
    await api(a, batch);
    return go(4);
  }
  if (a == "remaining") {
    flow = tasks[id].workflow;
    return go(0);
  }
  if (a == "folder" || a == "rename") {
    let f = $("#folder").value,
      name = prompt("目录名");
    if (!name) return;
    await api(a == "folder" ? "folder" : "edit", {
      id: f || null,
      name,
      ids: [f],
      spec: { name },
    });
  }
  if (a == "move" && !checked("run").length) throw Error("请先勾选实验实例");
  if (a == "move")
    await api("edit", {
      ids: checked("run"),
      spec: { folder: $("#destination").value || null },
    });
  if (a == "meta") {
    let r = get(id),
      text = prompt(
        "名称、标签、目的、备注和归档",
        JSON.stringify({
          name: r.name,
          tags: r.tags || "",
          purpose: r.purpose || "",
          notes: r.notes || "",
          archived: !!r.archived,
        }),
      );
    if (!text) return;
    await api("edit", { ids: [id], spec: JSON.parse(text) });
  }
  if (a == "retention") {
    let keep = Number(
      prompt("至少保留最近几份？仅本次清理未引用的旧检查点", get(id).keep || 3),
    );
    if (!keep) return;
    let candidates = await api(a, { id, keep });
    if (!candidates.length) {
      alert("无可清理的检查点");
      return;
    }
    if (!confirm("确认永久清理 " + candidates.join(", "))) return;
    await api(a, { id, keep, candidates, confirm: true });
  }
  if (a == "delete") {
    let d = await api("detail", { id });
    if (!confirm("永久清理 " + id + "？引用 " + d.usedBy.join(", "))) return;
    await api(a, { id, confirm: true });
  }
  if (a == "restoreA") {
    let x = get($("#versions").value);
    spec = { ...x.spec, previous: x.id };
    return analysis();
  }
  if (a == "analyze" || a == "formal") {
    spec = {
      ...JSON.parse($("#spec").value),
      protocol: $("#filterP").value || null,
      ids: checked("evaluation"),
      formal: a == "formal",
    };
    let x = await api("analysis", { spec });
    spec.previous = x.id;
    await go(3);
    return chart(x);
  }
  if (a == "chart") return chart(get(id));
  if (a == "html") {
    let report = (await api("detail", { id })).record,
      snap = report.snapshot;
    await chart(snap.analysis);
    let png = await Plotly.toImage($("#plot"), {
      format: "png",
      width: 1100,
      height: 600,
    });
    let html = `<!doctype html><meta charset=utf-8><title>About EEG</title><style>body{font:16px/1.6 system-ui;margin:5%;max-width:1100px}img{width:100%}pre{white-space:pre-wrap;overflow-wrap:anywhere}td,th{padding:6px;border-bottom:1px solid #ccc}</style><h1>${esc(snap.analysis.spec.name)} · v${report.version}</h1><p>${esc(id)} · ${date(report.created)} · 分析 ${snap.analysis.id}</p><h2>计算结果</h2><img src="${png}">${$("article table").outerHTML}<h2>统计与配对</h2><pre>${pretty(snap.analysis.statistics || snap.analysis.pairs)}</pre><h2>研究解释（用户填写）</h2><pre>${esc(report.interpretation)}</pre><details><summary>方案进度、异常与溯源记录</summary><pre>${pretty(snap)}</pre></details>`;
    return download(new Blob([html], { type: "text/html" }), id + ".html");
  }
  if (a == "report" || a == "revise") {
    let prev = a == "revise" ? get(id) : null,
      notes = prompt("研究解释（与计算结果分开保存）", prev?.spec.notes || "");
    if (notes === null) return;
    await api("report", {
      spec: { analysis: prev?.spec.analysis || id, notes, previous: prev?.id },
    });
  }
  if (["paused", "save", "resume", "cancelled"].includes(a)) {
    if (a == "cancelled" && !confirm("取消该执行？")) return;
    await api(a, { id });
  }
  return go(page);
}
document.onclick = (e) => {
  let b = e.target.closest("[data-a]");
  if (!b) return;
  e.preventDefault();
  b.disabled = true;
  action(b.dataset.a, b.dataset.id, b.textContent)
    .catch(error)
    .finally(() => (b.disabled = false));
};
setInterval(async () => {
  if (page !== 4 || modal.open || $("details[open]") || !state) return;
  try {
    let x = await api("state");
    if (page === 4) {
      state = x;
      monitor();
    }
  } catch (e) {
    error(e);
  }
}, 2000);
go(0).catch(error);

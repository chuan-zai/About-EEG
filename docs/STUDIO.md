# About EEG 研究工作台

## 安装与首次验证

在仓库根目录执行。需 Python 3.10+，根据硬件选择合适的 PyTorch。Windows 可用 START_CONSOLE.cmd。

```sh
python -m pip install -e '.[test]'
python -m eeg_transfer.console
```

访问 http://127.0.0.1:8765/ 并输入终端的 Access token。每个项目目录只开一个服务，远程使用 SSH 转发。访问令牌可操作计算和下载敏感数据，勿公开端口。浏览器关闭不终止任务，退出服务前先暂停。旧版审计、脚本及原任务记录在 /legacy。两个入口会互斥检查运行中的任务。

1. **自动化实验** 默认选择模拟 S01、20 步计划，训练到第 4 步后做 T 验证。先保存版本，预览后确认入队。模块右侧按钮控制顺序、复制、禁用和删除，点击标题折叠。切换数据时编辑 JSON 后点更新范围。生产数据设 `synthetic:false`，受试者用 1 到 9，组和种子均可用逗号分隔，任务按笛卡尔积串行运行。核对任务数、设备和存储后再确认。
2. **运行监控** 显示当前模块、更新速度、损失及队列。展开日志后暂停自动刷新便于阅读。ETA 使用本段已完成更新的平均计算时间，只估算当前训练模块，未计后续评价或其他任务。CPU 和内存为系统值，显存为本进程 PyTorch 分配量。暂停、取消和手动保存请求在更新边界处理，其他耗时模块可能需等待结束。取消不可恢复执行记录，仍可从已有检查点开新流程。
3. **数据管理** 选择目录后新建子目录。批量移动时先筛选并勾选实验，再用第二个目录框选择目标，留空表示移回未分类。打开详情查看损失、检查点、评价与模块日志。继续训练、历史重评和分支会带入原配置。下载文件以 UUID 命名，格式见下文。
4. **实验方案** 加载清单，查看缺项。单行生成剩余流程可编辑，勾选多行可预览后提交正式任务。没有真实数据时先准备数据。方案不会限制自由实验组。
5. **结果分析** 可勾选固定评价，或不勾选并设置动态规则。保存会产生独立快照。恢复版本、修改条件后再次保存保留旧版。查看图表、记录、JSON，生成有独立解释字段的报告。可从报告生成新版或导出含 PNG、表格、引用和进度的 HTML。报告、原始数据及导出均需遵守数据许可和访问限制。

## 工作流与科研约束

工作流版本保存 subjects、groups、seeds、options 和 modules。以下是可提交给带 Bearer 认证的 POST /api/studio 的预览请求。将 op 改为 enqueue 会真正入队。

```json
{
  "op":"preview",
  "spec":{
    "name":"模拟分段验证",
    "subjects":[1],"groups":["A0"],"seeds":[42],
    "options":{"synthetic":true,"steps":1000,"dim":8,"layers":1,"time":10,"batch_size":1},
    "modules":[
      {"type":"init"},
      {"type":"train","target":200,"interval":100},
      {"type":"evaluate","method":"random25","storage":"sample"},
      {"type":"train","target":300},
      {"type":"evaluate","method":"outside14"},
      {"type":"collect"},{"type":"report"},{"type":"export"}
    ]
  }
}
```

- 可选模块依次包括 download、check、preprocess、split、normalize、plan、init、load、train、save、evaluate、collect、statistics、report、export。模型可在同一流程重新初始化。禁用用 enabled=false。依赖自动补齐，禁用必要上游模块不绕过数据检查。collect、statistics 和 export 针对当前矩阵单元已有评价。跨任务比较使用结果分析。
- 默认参数继承 configs/rq1-suite.json。自由配置允许 model_version、dim、layers、patch_size、lr、weight_decay、split_seed、time、stride、batch_size、steps、synthetic。保留原始 BNCI 通道、剔除与单位规则，归一化只在 T 训练 trial 拟合。模拟数据只用于 S01 工程验证。
- steps 固定整份配对计划的基础更新预算。A1–A3 的 exposure 和 extra 预算由原调度函数决定。多组共用滑条取可执行上限的最小值。增加计划长度会改变已打乱的事件流，只能新建计划从头开始。训练 target 是累计目标，200→300 只消费索引 200 到 299 的事件。interval=0 关闭周期保存。初始化、训练模块结束和暂停保存，手动 save 允许同一步多份快照。
- load 指定 checkpoint ID 与 mode。continue 只接受最新点并沿用 Run。evaluate 只读，可重复产生 Evaluation。branch 建新 Run，保留来源，可改 lr 或 weight_decay 并保留 AdamW 矩估计。其他不兼容修改拒绝加载。使用确定性算子，完整保存模型、AdamW、Python/NumPy/Torch/CUDA RNG、步数、计划与资产引用、配置、代码和环境摘要。当前没有 AMP 或调度器。恢复重新检查文件摘要、配置、环境、数据、归一化与事件摘要。不可跨版本强行恢复。
- 训练异常在可确认更新完成时尝试保存。服务重启将运行中及排队任务标记 interrupted，检查日志后恢复。恢复以持久化模块游标和最近有效保存点为准，强制断电可能重放未保存更新。保留所有尝试日志，分析中不要把重放当成新样本。最新点损坏需显式选择更早的完整点分支。
- 开发评价仅用 validation。test 需明确确认、固定 RQ1 配置、审计数据摘要、原计划完整终点及相同 mask 摘要。只有最早创建的合规实例可使用 E。分支、模拟数据和调试参数不计入正式清单。不得用 E 调参、选择检查点或重复挑选实例。
- random25 中的 inside8 与 outside14 是同一遮蔽方案下的区域统计。独立 outside14 任务只有 8 个电极可见。汇总使用 sqrt(Σ平方误差 / Σ目标元素)，电压单位 V。评价保存原始统计、每通道、mask 种子和每试次的 [SSE_V², count]。stats 不留额外波形，sample 留首个窗口，full 保留全部并可能占大量内存。wave NPZ 的 waves 维度为窗口 × 4 × 电极 × 时间，依次为反标准化信号、模型输出、遮蔽位置及有符号误差。解释时只对目标元素评分。

## 分析与方案

分析规则示例（页面内直接编辑）

```json
{"name":"T 验证阶段比较","filter":{"group":["A0","A2"],"split":"validation","method":"random25"},"sort":"step","group":"seed","x":"step","y":"rmse_V","chart":"line","paired":true}
```

filter 使用精确值或候选数组，可按 run、checkpoint、evaluation、folder、subject、group、seed、model_version、step、method、version、tags、formal 等筛选。顶层 from、until 为 Unix 秒。选择协议只使用其匹配的终点评价。分组结果 pooled 保留受试者、数据、阶段、任务和掩码边界。paired 要求受试者、种子、步数、数据和评价计划匹配，重复单元须先手选，输出相对 A0 的差值。探索性图表的记录数不是受试者数。训练耗时为创建分析时 Run 已记录的训练模块累计时间，不能直接解释成早期检查点的历史成本。

图表支持 line、bar、scatter、box、error（记录间总体标准差）、heatmap、pairs 与 electrodes。最后一项只选一条评价，用 MNE 标准 10-05 模板投影，不代表实测头皮坐标。可选指标含 rmse_V、inside8、outside14、电极名、seconds 和 training_seconds。波形图默认首个窗口，可指定通道。图表工具栏可下载 PNG。

RQ1 正式清单读取 reports/phase3/rq1-manifest.json 和 protocol-lock.json。预设规则为首个合规 Run、每个终点评价项目首条合规记录。匹配写入 recognition，兼容的方案共用引用。完整 RQ1 要求 T 验证和 E 测试各两种任务。校内展示版读取 configs/school.json 和 reports/console/school/rq1-manifest.json，要求 54 项的两套 E 终点评价。正式推断按所选方案执行，忽略探索性筛选，缺项拒绝推断。校内版复用 school_results，采用受试者级的 A2 减 A0 微伏差值。复用 summarize_loaded 的配对初始化核验、受试者内种子均值、受试者级符号翻转、bootstrap 与 Holm 校正。参见 reports/phase3/statistical-protocol.md。

## 架构、存储及恢复

- console.py 提供静态页面、Bearer 认证和 API。workbench.py 负责预览、队列、调度、游标及实际模块计时。session.py 调用既有 bnci、data、plans、models、masking、reconstruction，保留旧 experiment.run 的命令行接口。evidence.py 负责方案匹配、统计与报告。registry.py 管理 SQLite WAL、外键、历史增量与文件。前端为原生 JS，图表库从本机 Plotly 包提供。
- data/console/studio/catalog.sqlite 中 objects 保存 UUID、类型、时间和 JSON，links 提供多对多引用，history 记录变更。报告 → 分析快照 → 评价 → 检查点 → Run → 资产/模块 → 执行与工作流。Protocol 通过 recognition 关联。文件夹为逻辑引用，移动或重命名不改变 ID。执行计划与损失、异常独立留存。
- 大文件按 ID 存于同目录，先写临时文件，再原子替换，最后提交元数据。检查点为 PyTorch 文件，预处理为 NPZ，split、normalize、plan、mask 为 gzip JSON，export 为 JSON。原始下载在 studio/raw。优先使用 data/processed/Sxx.npz，缺失时使用已校验 MAT。原 Git LFS 指针不能代替数据。缓存按源摘要、上游 ID、参数、代码与环境标识，并复核文件 SHA-256。force=true 跳过读取并生成新资产。预览不推测未知上游的最终命中，模块日志为实际值。
- 仅空闲时允许确认后清理。Run 详情中的保留策略按最近 N 份列出可删旧点，确认后一次性执行。当前点、恢复点、分支、评价、方案和工作流引用受保护。清理公共缓存保留历史日志与删除标记。备份前暂停并退出服务，完整复制 studio 目录及外部源数据。数据库和文件分两步提交，强制断电可能遗留未登记文件，勿自动按文件名清除。
- 旧 jobs.json、审计、原始数据、历史 plans 和 results 保持原位。旧 checkpoint.pt 不含完整 RNG 和游标，不能自动导入为无缝续训。旧结果用 /legacy 和原命令分析。首次启动自动建立新目录，不修改恢复清单。更换代码前备份环境和整个目录，格式 v1 未提供跨版本数据库迁移器。

## 验证与限制

```sh
python -m pytest -q tests/test_studio.py
python -m pytest -q
python -m pip install playwright
python -m playwright install chromium
python scripts/studio_browser_smoke.py
```

当前实现面向单机单服务，未提供跨进程调度、多人权限、审签、通用插件编辑器或后台自动淘汰。大型快照、全波形和长任务历史未进行容量压测。尚无旧结果自动迁移、任意自建协议编辑器、用户自选正式绑定、自动跨架构转换、完整多维可视化筛选器或 RQ2/RQ3 专用实验算子。配置部分依赖 JSON，目录支持多级创建和重命名，未实现拖拽目录树。重复评价始终实际执行。正式全量、真实数据下载、CUDA 恢复及跨平台兼容性需另行验证。工程验证不产生研究结论。

# Dynamic Warehouse / LSMART 模拟器使用说明

[English user guide](SIMULATOR_GUIDE.en.md)

本说明适用于 Phase 2 Dynamic Warehouse（64 × 48 网格）的下单器、动态 LSMART 仿真和结果回放，主要介绍 Windows 与 VS Code 中的日常操作。

从 [Dynamic-Warehouse-LSMART](https://github.com/shmuffin1234/Dynamic-Warehouse-LSMART) 克隆或下载本项目，打开包含 `.vscode/` 和 `Dynamic_Warehouse/` 的根目录即可使用。Phase 1（60 × 40 地图）是另一个独立项目。[Phase 1 Benchmark](https://github.com/shmuffin1234/Multi-Agent-Path-Finding)

## 1. 模拟器概况与目录

动态仓库包含 A–F 六个储存区域、58 组矩形货架、116 个货架取放货点、I1/I2 两个入库站、O1–O4 四个出库站及 100 个停车位。下单器生成有释放时间的入库和出库订单，LSMART 在订单释放后分配机器人、规划路径并通过 ARGoS 执行，最后保存轨迹与订单结果。

```text
项目根目录/
├── .vscode/launch.json           # VS Code 运行菜单
├── Dynamic_Warehouse/
│   ├── main.py                   # 所有运行入口
│   ├── maps/floor.json           # 仓库地图原始配置
│   ├── config/demand.csv         # 分时段订单量与区域比例
│   ├── config/settings.json      # 仿真、订单及工作站参数
│   ├── src/                      # 地图、下单、规划、统计等 Python 代码
│   ├── integration/              # 动态 LSMART 引擎与任务分配 C++ 代码
│   ├── visualization/            # 回放网页及服务
│   ├── tests/                    # 自动测试
│   └── outputs/                  # 自动生成的实验与订单文件
└── SIMULATOR_GUIDE.zh-CN.md       # 中文使用说明
```

动态 LSMART 使用 RHCR 滚动时域规划、PBS 多机器人搜索、SIPP 单机器人搜索，失败时由服务端 PIBT 回退。独立 Python 模拟器使用带时空预约的 A*，并有安全时间区间搜索回退，适合快速调试仓库与订单逻辑。

## 2. 首次准备与 VS Code 操作

安装 Python 3.10 或更高版本、VS Code 的 Python 扩展和现代浏览器。运行动态 LSMART 还需要 Docker Desktop，启用 Linux containers 引擎。第一次构建引擎时需要联网下载固定版本的源码、基础镜像及编译依赖。

1. 用 VS Code 打开包含 `Dynamic_Warehouse` 和 `.vscode` 的新版项目根目录。
2. 在命令面板选择 **Python: Select Interpreter**，选择可运行的 Python 3.10+。
3. 打开 **Run and Debug**（`Ctrl+Shift+D`），从下拉菜单选择相应流程并点击绿色运行按钮（或按 `F5`）。在构建及执行 LSMART 前启动 Docker Desktop。

首次完整体验建议依次运行 **0. Test order generator → Generate orders → 1. Build LSMART → 2. Run LSMART (15 分钟) → 3. Verify LSMART → 4. View LSMART**。

| VS Code 菜单 | 用途 |
| --- | --- |
| 0. Test order generator（测试下单器） | 检查地图、订单分布、随机种子和订单释放逻辑 |
| Generate orders（生成24小时订单） | 生成一天订单目录、LSMART 地图和订单输入，方便检查下单器 |
| 1. Build LSMART（首次构建） | 首次使用或改动引擎代码后构建 Docker 镜像 |
| 2. Run LSMART（15 分钟） | 从 18:00 到 18:15 运行 30 台机器人的晚高峰短实验 |
| 3. Verify LSMART（验证最近完成的实验） | 重新校验最近完成实验的订单、规划及轨迹证据 |
| 4. View LSMART（回放最近完成的实验） | 在网页中回放最近完成的 ARGoS 实验 |
| Run LSMART（24 小时） | 运行从 00:00 开始的一整天仿真 |
| Verify historical / View historical LSMART | 输入已有的实验目录，校验或回放该次实验 |
| Open standalone warehouse（独立模拟器） | 启动独立 Python 网页模拟器，可快速切换需求模式和机器人数量 |

测试、订单生成和独立模拟器都可以用 Python 直接运行。每次动态 LSMART 执行也会自动生成本次实验所需的订单，无需预先执行 Generate orders。完成一轮实验后再开启另一轮长时间仿真，可避免同时争用计算资源。

## 3. PowerShell 运行命令

在项目根目录打开终端。下面使用 Windows Python 启动器 `py -3`，如果本机使用 `python` 命令，统一将 `py -3` 替换为 `python`。需要先确认选中的解释器版本。

```powershell
Set-Location .\Dynamic_Warehouse
py -3 --version
py -3 -B -m unittest discover -s tests -p test_demand.py -v
```

### 3.1 只生成订单

```powershell
py -3 -B main.py --lsmart-dynamic --days 1 --mode scheduled --fleet 30 --seed 42
```

终端会打印新目录 `outputs/lsmart-order-feed-*` 的路径。可查看其中的 `demand.csv`（订单表）、`feed.txt`（引擎输入）、`warehouse.json`（LSMART 地图）和 `input.json`（配置快照）。订单包含释放时间、入库或出库类型、储存区域、工作站、取货点、送货点和优先级。机器人在实际仿真时分配。

### 3.2 构建并运行 15 分钟 LSMART

启动 Docker Desktop，检查引擎类型，并在首次使用时构建。

```powershell
docker info --format '{{.OSType}}'
py -3 -B main.py --build-lsmart
```

第一条命令应显示 `linux`。构建成功后运行以下命令。

```powershell
py -3 -B main.py --run-lsmart-dynamic --start-hour 18 --seconds 900 --mode scheduled --fleet 30 --seed 42
py -3 -B main.py --verify-lsmart
py -3 -B main.py --replay-lsmart --port 8766
```

运行结束后，在浏览器打开 [LSMART 回放页面（8766）](http://127.0.0.1:8766/) 并点击 Play。通过 VS Code Remote Tunnels 使用远程电脑时，在 **Ports** 面板私下转发 8766，并打开面板提供的地址。停止网页服务可在终端按 `Ctrl+C`，或点击 VS Code 红色停止按钮。

### 3.3 运行整天实验

```powershell
py -3 -B main.py --run-lsmart-dynamic --days 1 --mode scheduled --fleet 30 --seed 42
py -3 -B main.py --verify-lsmart
```

一天等于 86,400 个模拟秒，实际运行耗时随硬件、订单负载和机器人数量改变。默认实验使用 10 Hz 物理时钟，即 864,000 个 tick。先以 15 分钟实验确认环境及参数，再进行耗时较长的整天实验。

### 3.4 独立模拟器与参数

```powershell
py -3 -B main.py --serve --port 8765 --start-hour 0
```

打开 [独立模拟器（8765）](http://127.0.0.1:8765/)，可在网页中修改 Demand 和 Robots。

| 参数 | 含义及示例 |
| --- | --- |
| `--fleet 30` | 10–100 台机器人 |
| `--seed 42` | 随机种子，动态 LSMART 支持 0–2147483647 |
| `--mode scheduled` | 订单需求模式，可选 uniform、scheduled、noisy、shocks |
| `--scale 1.75` | 订单强度倍数，例如 0.35、1、1.75 |
| `--start-hour 18` | 从当天 18:00 冷启动，机器人初始在停车位 |
| `--seconds 900` | 仿真时长。动态 LSMART 可使用 1–86,400 秒，或用 `--days 1` |
| `--unmatched` | 保留噪声或突发需求带来的每日订单量变化 |
| `--output outputs/my_run` | 指定新的实验目录，目录必须尚不存在 |

`--seconds` 与 `--days` 二选一。所有可用参数可执行 `py -3 -B main.py --help` 查看。

## 4. 更改地图、下单策略和算法

本节文件路径均相对于 `Dynamic_Warehouse/`。

### 4.1 地图从哪里来，如何修改

原始地图是 `maps/floor.json` 中直接定义的固定仓库布局。`src/floor.py` 的 `Floor` 类将此配置转换为障碍物、道路、取放货点、停车位和工作站，并校验可达性。下单器从这些有效位置选取任务起点与终点，`src/lsmart.py` 的 `geometry()` 将同一地图转换为各次 LSMART 实验所需的 `warehouse.json`。浏览器从 `/floor` 接口读取该实验的地图数据后绘制。

| `maps/floor.json` 字段 | 修改内容 |
| --- | --- |
| `width`, `height` | 网格宽、高，默认 64、48 |
| `zones` | A–F 货架区。`axis` 为货架方向，`width` 为货架宽度，`lanes` 为货架排坐标，`runs` 中每项为起点与长度 |
| `pack_islands` | 包装岛矩形，格式为 `[x, y, 宽, 高]` |
| `stations` | O1–O4 出库站和 I1–I2 入库站的格子坐标 |
| `parking_rows`, `parking_ranges` | 停车区的行和列范围 |
| `intersections`, `region_splits` | 交叉口观测区域与区域划分 |

例如 A 区的 `axis: "y"` 表示纵向货架，`lanes` 是各排所在的 x 坐标，`runs: [[5,6],[14,7]]` 表示从 y=5 开始长 6 格，以及从 y=14 开始长 7 格的两段货架。坐标从左上角 `(0,0)` 开始，格子 ID 为 `y × width + x`。

修改地图后先在终端验证几何，然后重新生成订单和运行仿真。

```powershell
py -3 -B -c "from src.floor import Floor; f=Floor(); print(f.w, f.h, len(f.free))"
```

地图验证要求服务位置互不重叠、道路连通且停车区和工作站可达。更改整体尺寸时还需同步调整 `visualization/app.js` 中依赖 64 × 48 的绘制与坐标逻辑，以及针对默认地图的测试预期。回放历史实验时会读取该次 `input.json` 中保存的地图快照，新地图将用于新实验。

### 4.2 更改下单数量与订单分布

| 文件 | 作用 |
| --- | --- |
| `config/demand.csv` | 每个时间段的订单速率（`orders_per_hour`）、A–F 区域百分比及入库比例（`inbound_fraction`） |
| `config/settings.json` | 默认机器人数量、种子、订单强度、工作站权重、取放货服务时间、优先级概率及噪声/突发参数 |
| `src/demand.py` | 订单到达过程、取送货点选择、需求模式和按时间释放逻辑 |

默认设置为 30 台机器人，seed 42，取货服务 12 秒，放货服务 20 秒，并允许约 8% 的订单为优先订单。分时订单表中，例如 `17,20,360,5,10,10,15,35,25,.08` 表示 17:00–20:00 的基础速率为每小时 360 单，A–F 区域百分比分别为 5、10、10、15、35、25，入库比例为 8%。

四种订单需求模式分别用于以下实验。

- `uniform`：全天恒定订单速率、各储存区均匀需求。
- `scheduled`：采用 CSV 的分时段订单速率和空间需求。
- `noisy`：在 scheduled 基础上加入随机波动。
- `shocks`：加入短时需求高峰，增加某个区域及出库站的压力。

研究比较时可固定 seed、fleet、map 和 scale，改变 mode，再分别保存和校验每次实验。默认 matched 模式使不同需求模式具有匹配的每日总订单强度，启用 `--unmatched` 可保留总量波动。

### 4.3 修改机器人调度或路径规划算法

| 文件 | 可修改的算法逻辑 |
| --- | --- |
| `src/planning.py` | 独立 Python 模拟器的时空 A*、安全时间区间搜索、路径预约与机器人距离排序 |
| `src/simulation.py` | 独立模拟器的订单释放、任务分配、运动执行与安全检查 |
| `integration/Dispatch.h` | 动态 LSMART 的订单优先级队列、最近可用机器人分配、工作站占用和任务状态逻辑 |
| `integration/WarehouseAssigner.cpp` | LSMART 执行服务器接入、规划结果检查和任务状态回传 |
| `integration/launch.py` | 实际启动 RHCR/PBS/SIPP/PIBT 的引擎参数 |
| `src/dynamic_lsmart.py` | 动态运行、引擎版本、规划窗口、调用周期、实验清单与输入导出 |
| `integration/patch.py`、`integration/Dockerfile` | 将自定义修改应用到固定版本的上游 LSMART C++ 源码并重新编译 |

当前动态引擎使用 RHCR（规划窗口 10 个时间步、默认每 20 个 tick 调用一次）、PBS、SIPP、PIBT 回退，规划超时参数为 1 秒。命令行 `--planner` 用于静态兼容性测试。动态引擎若要更换求解器，需要相应修改启动配置、运行清单及验证逻辑。可选的静态兼容性执行使用从 Phase 1 独立仓库构建的 Docker 镜像，动态仿真使用本项目自己的镜像。

首次构建会把固定版本的源码压缩包保存到项目根目录下 `.runtime/dynamic/upstream/lsmart.tar.gz`。其中的 `planner/RHCR/src/PBS.cpp`、`SIPP.cpp` 等是上游搜索算法的实现。研究修改可通过 `integration/patch.py` 或构建流程应用到这些源文件，随后运行 `py -3 -B main.py --build-lsmart` 并重跑短实验。修改 Python 地图或订单配置后，直接开启新实验即可读取新配置。

## 5. 网页回放和实验结果

常用网页控制包括 Play/Pause、单步、时间滑块、播放速度，以及 Robots、IDs 和 Paths 的显示开关。点击机器人可跟随其路径，悬停可查看订单和状态。动态 LSMART 回放使用已经保存的物理轨迹，有新的需求或机器人数量需要重新运行实验。

| 网页图层/指标 | 含义 |
| --- | --- |
| Floor plan | 货架、取放货点、停车区、工作站和观测交叉口 |
| Expected demand | 当前各储存区的期望订单占比 |
| Released orders | 最近五分钟已释放订单的空间分布 |
| Robot traffic | 最近五分钟进入各格子的机器人次数 |
| Waits / Stationary | 非服务状态下的静止时间，反映等待和拥堵 |
| Released / Pending / Active / Completed | 已释放 / 等待分配 / 已分配未完成 / 已完成放货的订单数 |
| Robot utilization / Station queue | 最近五分钟机器人忙碌比例、工作站队列等 |

动态 LSMART 每次运行会新建 `outputs/dynamic-lsmart-*`。主要结果文件如下。

| 文件 | 内容 |
| --- | --- |
| `input.json`, `run.json`, `warehouse.json` | 配置和地图快照、源码/引擎信息、输入哈希、机器人初始状态 |
| `demand.csv`, `feed.txt` | 原始订单目录及供 LSMART 使用的释放序列 |
| `orders.csv` | 每个订单的释放、分配、取货、送达和完成时间等，未完成阶段的字段可为空 |
| `events.csv` | 订单与机器人事件、服务确认和完成事件 |
| `plans.csv` | 规划请求、响应、实际求解器及耗时等 |
| `poses.bin` | 10 Hz ARGoS 物理位置轨迹（厘米精度，以机器人 ID 对应） |
| `stats.json`, `engine.log` | 原生引擎统计与诊断日志 |
| `status.json`, `verification.json` | 实验状态、校验结果及可重复核对的文件哈希 |

需要回放或导出指定历史实验时，将以下 `$runDirectory` 的值替换为终端中打印的实际完整路径。

```powershell
$runDirectory = '.\outputs\你的实验目录'
py -3 -B main.py --verify-lsmart $runDirectory
py -3 -B main.py --export-lsmart $runDirectory --intervals 1 5 15 30 60
py -3 -B main.py --replay-lsmart $runDirectory --port 8766
```

导出会创建新的 `outputs/lsmart-tables-*` 目录，包含按指定分钟间隔采样的需求、区域、机器人、队列、流量等研究数据。回放和导出均以已保存轨迹及该次参数为准。

### 实验通过的检查项

- `status.json` 中的 `status` 为 `complete`，`verification.json` 中的 `result` 为 `passed`。
- 已释放订单数等于 Pending + Active + Completed。已完成订单以放货服务完成事件计数。引擎原生 `total_finished_tasks` 另作 ADG 目标统计。
- 默认 30 机器人、scheduled、seed 42 的 18:00–18:15 配置产生 86 个订单、9,000 个物理 tick。整天配置产生 4,826 个订单、864,000 个物理 tick。固定配置和 seed 下的订单数量可用于核对输入。实际完成量、规划耗时和物理轨迹可能随机器与运行情况变化。

## 6. 常见问题

| 问题 | 检查与处理 |
| --- | --- |
| VS Code 中没有上述运行菜单 | 确认打开了包含 `.vscode/launch.json` 的 Phase 2 项目根目录，并安装 Python 扩展 |
| Python 命令无法执行 | 安装 Python 3.10+，在 VS Code 选择其解释器，终端确认 `py -3 --version` 或 `python --version` |
| Docker 或构建失败 | 检查 Docker Desktop 是否运行、Linux 容器引擎是否可用，以及首次构建时的网络连接 |
| 报告找不到已完成的实验 | 先执行一次动态 LSMART 并确认 `status.json` 为 `complete` |
| 浏览器打不开或端口被占用 | 先停止旧网页服务，再启动回放；也可使用 `--port 8767` 并打开相应端口 |
| 地图校验失败 | 查看错误所指的货架、站点、观测区和停车位，检查重叠及道路连通性 |
| 仿真中断或失败 | 查看本次目录中的 `status.json`、`engine.log`、`plans.csv` 和 `events.csv`，修复后重新运行产生一个新实验目录 |
| 修改设置后回放仍显示原地图 | 回放载入的是原实验的 `input.json` 快照，需要生成新订单并运行新实验后查看其结果 |

本仓库中的 `START_HERE.md`、`Dynamic_Warehouse/README.md` 和 `Dynamic_Warehouse/LSMART.md` 提供更多运行命令、算法说明、数据字段及验证依据。

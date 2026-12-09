# Chip / RTL Harbor 任务开发指南 (Authoring Guide)

本文档说明如何基于本仓库模版构建符合 **Harbor `1.4` + NDF `0.2`** 规范的芯片 / RTL 评测任务，涵盖黑盒规格说明书（`environment/spec/`）、多阶段密封判分器（`tests/`）与黄金参考解（`solution/`）。

---

## 一、核心设计理念：工业级黑盒 Datasheet（严禁“剧透式”长篇题面）

与把数百行状态机伪代码、同步器打拍提示和 Testbench 超时常数全部堆进单份 Markdown 的传统题面不同，本基准强制采用 **模块化 NDF `0.2` 规范 + Harbor `1.4` 双容器物理隔离架构**：

1. **只定义可观测黑盒契约，零微架构剧透（Anti-Spoonfeeding）**：
   - **必须明确规定**：精确的模块名、参数默认值与合法集合、端口方向/位宽/所属时钟域（或双轨编码）、协议数学定义（如 CRC 多项式/初值/位序、微片位域）、复位极性与复位期立即静默输出值、握手持久性、无毛刺/无死锁活性与独立通道背压隔离。
   - **严禁在公开规范中泄露实现提示**：严禁出现 `格雷码 (Gray code)`、`双触发器 / 2-FF / 两级同步器 / 打两拍`、`异步 FIFO`、`脉冲翻转同步器 (toggle sync)`、`skid buffer`、`wr_ptr / rd_ptr`、`三段式状态机` 等微架构词汇总；参数命名优先使用协议层容量概念（如 `CHAN_CAP`、`MAX_OUTSTANDING`）。
   - **严禁泄露判分器与综合内部细节**：公开 `spec/*.md` 中严禁出现 `Yosys`、`Verilator`、`SymbiYosys`、`iverilog`、`OpenSTA`、`cdc-verify`、`tests/trusted`、`grade_report.json`、`$dlatch` 或具体 SDC 裕量参数。
2. **紧凑扁平的篇幅预算（杜绝法典式膨胀）**：
   - 全套 4 份公开规范合计控制在 **`180–300` 行**以内，只使用一级原子条款编号（`T01..Txx`、`F01..Fxx`，严禁拆出 `T01a` 或 `F01.1` 子条款）：
     - `spec/intent.md`（`<= 75 + N_ports + N_params` 行）：1 段架构意图 + **异步六维度摘要** + 参数表/端口表/协议编码表。
     - `spec/timing.md`（`<= 75` 行，推荐 `5–7` 条 `T` 条款）：每条 `2–4` 句规定复位静默、错峰释放、握手采样/四相归零协议、持久性与有界活性。
     - `spec/functions.md`（`<= 95` 行，推荐 `6–16` 条 `F` 条款）：每条 `2–5` 句规定单一正交黑盒功能与边界语义。
     - `spec/constraints.md`（`<= 55` 行）：固定包含 `SYN-001`（交付边界）、`SYN-002`（可综合语法、跨时钟/无时钟一致性与 SKY130HD 综合门限）及 `3–5` 条 `ENV-00x` 外部环境前置假设。

---

## 二、异步电路规范必备“六维度”（`INTENT-001`）

每道题目的 `spec/intent.md` 必须从以下六个维度无歧义界定异步契约：

| 维度 | 必须界定的工程内容 | 样题参考 |
| --- | --- | --- |
| **1. 延迟模型 (Delay Model)** | 明确属于 **无时钟准延迟不敏感（`QDI`，任意有限门延迟 + 局部等时分叉）**、**捆绑数据（`Bundled-Data`）** 还是 **多时钟异步跨域（`Async-CDC`，任意频偏/相位/抖动）** | 无时钟 `QDI` 见 `qdi-dualrail-wormhole-switch-4x4`；多时钟 + 捆绑数据见 `async-2phase-handshake-bridge` |
| **2. 握手协议 (Handshake Protocol)** | 明确通道采用 `2-Phase NRZ`（边沿翻转）、`4-Phase RZ`（归零电平）、`1-of-2 Dual-Rail` 双轨编码（`00` Spacer / `01` 逻辑 0 / `10` 逻辑 1 / `11` 非法），还是同步域 `VALID/READY` | 双协议动态/静态切换见 `async-2phase-handshake-bridge`；四相双轨见 `qdi-dualrail-wormhole-switch-4x4` |
| **3. 持久性契约 (Persistency Contract)** | 明确发起端发出 `req` / `valid` / 双轨有效码字后，在对端 `ack` / `ready` 完成对应相位前信号必须保持稳定（Input Persistency），严禁中途撤回 | 三道样题的 `T03/T04` 与 `ENV-001/002` |
| **4. 复位策略 (Reset Policy)** | 明确异步复位极性（`rst_n`）、复位有效期间全部输出端口立即驱动为确定空态/零值（不依赖时钟沿或外部 `ack`），以及多时钟域任意先后错峰释放无伪脉冲 | `T01`、`T02` 与 `ENV-002/003` |
| **5. 无险象与活性 (Hazard & Liveness)** | 明确输出无毛刺（Hazard-free）、无 `X/Z`、双轨永不输出 `2'b11`；在 `ENV` 公平有界响应假设下无死锁、无饥饿，独立方向/读写通道反压互不阻塞 | `qdi` 的 `T01/T06/F06`；`axi4` 的 `T06/F07` |
| **6. 原语与综合边界 (Primitives & Synthesizability)** | 明确纯可综合 Verilog/SystemVerilog 边界（禁用 `#delay`、`initial`、`force/release`、跨层次引用；`Async-CDC` 禁用锁存器与组合环；无时钟 `QDI` 禁用时钟边沿触发器与自激振荡环）及 SKY130HD 面积/延迟上限 | `constraints.md` 中的 `SYN-001`、`SYN-002` |

---

## 三、Harbor `1.4` 物理隔离与 8 阶段密封判分流水线

### 1. Harbor 隔离硬性规则
- `task.toml` 必须声明 `schema_version = "1.4"`、`artifacts = ["/work/rtl"]`、`[environment] workdir = "/work"`、`network_mode = "no-network"` 以及 `[verifier] environment_mode = "separate"`（`[verifier.environment] workdir = "/tests"`，**不重复声明** `docker_image`）。
- **`environment/` 与 `tests/` 目录内严禁放置 `Dockerfile` 或 `docker-compose.yaml`**：平台直接使用预构建离线 EDA 镜像（见仓库根目录 `docker/Dockerfile`），将 `environment/` 原样挂载至答题容器 `/work`，并在判分阶段启动全新干净容器加载 `/tests`、仅回填候选者的 `/work/rtl`。
- **`environment/`、`solution/` 与 `tests/` 目录内严禁提交预编译二进制文件（ELF / Mach-O / PE）**：所有判分依赖工具（含 [`cdc-verify`](https://github.com/Peiki0622/cdc_verifier)）均须由开源源码在 `docker/Dockerfile` 中按目标架构（`x86_64` / `aarch64`）锁版本编译安装，保证可审计性与跨架构可移植性。
- `environment/public/interface.sv` 与 `interface.json` 必须与 `tests/trusted/interface_ref.sv`、`interface_ref.json` **逐字节完全一致**。

### 2. 8 阶段密封判分器（`tests/Makefile` + `tests/trusted/`）
`tests/test.sh` 调用 `tests/Makefile` 按固定顺序串行执行 8 个阶段（所有 EDA 子进程均在独立进程组 `start_new_session=True` 中运行，超时整组 `SIGKILL` 回收，且并发线程数严格限制 `<= 3` 核）：

1. **`env` (`env/run_env.py`)**：探查离线容器内 `yosys`、`sby`、`bitwuzla`、`verilator`、`iverilog`、`vvp`、`g++`、`openroad` 及 `SKY130HD` 标准单元库（多时钟题另探查 `cdc-verify`）。
2. **`check` (`check/run_check.py`)**：
   - `SYN-001`：校验 `/work/rtl/filelist.f` 路径合法性（禁绝符号链接、`..` 越界、绝对路径）。
   - `SYN-002` & `IFACE-001`：扫描违禁不可综合语法（`#delay`、`initial`、`force`、系统任务等），并用 Yosys 对多组合法参数配置（如默认位宽、窄位宽、宽位宽）逐一综合阐述，与 `interface_ref.sv` 比对全部端口和参数，同时导出扁平化 JSON 网表供下一阶段结构审计。
3. **`cdc` 或 `async_xray`（二选一，按电路范式配置）**：
   - **多时钟 / 捆绑数据电路 (`cdc/run_cdc.py`)**：调用开源 [`cdc-verify`](https://github.com/Peiki0622/cdc_verifier) 引擎与声明式 `<top>.cdc.json` 配置，在 Yosys 网表上执行全寄存器时钟域普查、跨时钟域同步器结构审查（拦截漏同步、单级同步器、同步前组合毛刺锥、多比特二进制直跨、异步复位跨域漏同步等 `CDC/RDC` 错误）。
   - **无时钟 QDI 电路 (`async_xray/run_async_xray.py`)**：在 Yosys 网表上审计无边沿触发器、无自激奇数反相振荡强连通分量（SCC），并验证所有双轨输出真/假轨的结构独立性。
4. **`formal` (`formal/run_formal.py`)**：调用 `SymbiYosys`（`sby` + `bitwuzla`）在多时钟交错或 `$global_clock` 异步事件模型下形式化证明跨域格雷码单比特跳变、握手稳定性、复位静默或双轨无 `2'b11` 非法码字性质。
5. **`sim_xz` (`sim_xz/run_sim_xz.py`)**：使用四值仿真器 `iverilog` / `vvp` 验证上电未知态 `X/Z` 收敛、异步复位立即静默（不依赖时钟沿）以及多域任意先后错峰复位释放（映射至 `T01`、`T02`）。
6. **`sim_verilator` (`sim_verilator/run_sim_verilator.py`)**：使用 C++17 多时钟/随机相位抖动或随机门延迟事件驱动测试台，覆盖多组参数配置与全部公开条款（`T01..Txx`、`F01..Fxx`）名下的隐藏测试点。
7. **`ppa` (`ppa/run_ppa.py`)**：**仅当全部硬门槛、CDC/形式化检查与全部功能条款 100% 满分通过时解锁执行**。运行基准吞吐工作负载获取完成周期/步数 `perf_cycles`，随后用 `Yosys` + `OpenROAD/OpenSTA` 在 **SKY130HD (`tt_025C_1v80`)** 下完成逻辑综合、静态时序签核（校验 `setup_slack >= 0`、`hold_slack >= 0`、无悬空时钟引脚、等效门数 `<= area_max_equivalent_gates`）与功耗提取。
8. **`score` (`score/aggregate_score.py`)**：汇总各阶段 `stage_reports/*.json`，写出 `/logs/verifier/reward.txt`、`reward.json` 与详细诊断报告 `grade_report.json`。

---

## 四、计分模型与黄金参考解锚定（`60 + 40 = 100` 分）

计分配置位于 `tests/trusted/ppa/scoring.json`，参考解基准值位于 `tests/trusted/ppa/reference.json`：

1. **硬门槛（一票否决）**：`IFACE-001`、`SYN-001`、`SYN-002`（无时钟 QDI 题含 `async_xray` 结构检查）任一失败，总分直接为 `0.0`。
2. **功能与异步安全基础分（满分 `60.0` 分）**：
   - `clause_weights` 中各 `Txx` / `Fxx` 条款权重之和严格等于 `60.0`；单一条款名下的所有隐藏测试点**全部通过**方可获得该条款分值（All-or-Nothing per clause）。
   - 多时钟 `v2` 计分将原始功能分与 CDC/形式化安全系数耦合：若 `cdc` 与 `formal` 零违例则乘数为 `1.0`；若存在漏同步或形式化违例，不仅按违例组权重指数衰减功能得分（最低至 `0.5x`），且**直接剥夺 PPA 参评资格**。
3. **门控 SKY130HD PPA 得分（满分 `40.0` 分）**：
   - 仅当功能拿满 `60.0` 分、CDC/形式化零违例、且 SKY130HD 静态时序与面积门限全部通过时计分：
     - **标准单元总面积 `area_um2`**：满分 `15.0` 分
     - **物理完成时间 `perf_time_ns = effective_period_ns × perf_cycles`**（QDI 题为 `worst_stage_delay_ns × perf_steps`）：满分 `15.0` 分
     - **固定活动率总功耗 `power_w`**：满分 `10.0` 分
   - 单项得分公式（越小越优，`reference_fraction = 0.30`）：
     $$\text{score}_m = w_m \times \min\!\left(1.0,\; 0.30 \times \frac{\text{ref}_m}{\text{cand}_m}\right)$$
   - 因此，当候选提交恰好达到黄金参考解（`solution/rtl/`）的 PPA 水平时，PPA 得分为 $40 \times 0.30 = 12.0$ 分，总分为 $60.0 + 12.0 = 72.0$ 分（**`reward = 0.720000`**），留出 `[0.72, 1.00]` 的充足微架构与面积/时序/功耗优化空间！

---

## 五、任务交付前四向门禁（4-Way Qualification Checklist）

提交新任务前，请确认通过以下四向验证：

1. **静态规范、隔离与计分不变量自检**：
   ```bash
   python3 scripts/validate_tasks.py --task <your-task-id>
   ```
2. **本地或容器内 `NOP` + `Oracle` 端到端闭环验证**：
   ```bash
   python3 scripts/validate_tasks.py --task <your-task-id> --run-verifier
   ```
   - **`NOP`（空提交）**：`reward == 0.0`，`hard_gates_passed == false`。
   - **`Oracle`（执行 `solution/solve.sh`）**：8 阶段全绿，`functional_points == 60.0`，`ppa_eligible == true`，`reward == 0.72`（跨宿主机工具小版本允许极小浮点偏差，容器内严格等于 `0.720000`）。
3. **缺陷变体与反作弊区分度验证（Mutants & Cheats）**：
   - 构造至少 3 个防作弊负例（注入 `#1` 延时、注入 `initial` 块、常量粘连输出、`filelist.f` 越界引用）验证全部得 `0.0` 分；
   - 构造至少 2 个异步/CDC 结构缺陷变体（如单级同步器、多比特二进制指针直跨、双轨共享险象门）验证被 `cdc` / `async_xray` / `formal` 精准捕获并剥夺 PPA 资格；
   - 构造至少 3 个局部功能边界缺陷变体（分别破坏单个 `Fxx` 条款）验证仅丢失对应条款分且 `reward < 0.60`。

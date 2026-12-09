---
doc_id: DOC-CONSTRAINTS
status: active
authority: normative
owner: rtl-team
---

# 交付边界与环境假设（L1）

## RTL 交付边界与文件清单 {#SYN-001}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

可综合 RTL MUST 全部置于 `/work/rtl/` 下并由 `/work/rtl/filelist.f` 按编译顺序列出相对路径，覆盖顶层模块 `axi4_async_burst_bridge` 的完整实现。清单 MUST NOT 引用 `/work/rtl/` 之外的文件、绝对路径、上级路径、外部单元库或厂商原语，MUST NOT 包含测试平台、仿真专用代码或临时产物；`/work/public/` 与 `/work/spec/` 为只读目录。

## 可综合语法、跨域一致性与物理门限 {#SYN-002}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

交付 RTL MUST 为纯可综合 SystemVerilog：MUST NOT 使用 `#delay`、`initial` / `final`、`force` / `release`、非综合系统任务、电平敏感锁存器、组合逻辑环或专用异步原语/厂商工艺宏单元。跨时钟域传输的五个 AXI4 输出通道（`m_aw*`、`m_w*`、`m_ar*`、`s_b*`、`s_r*`），在目标端口 `valid` 为高及按 `T03` 成交期间，其全部负载与控制字段 MUST 与对应已成交源拍完全一致（依 `F01`–`F04`、`F06`），不得出现混合或中间撕裂取值。在 SKY130HD 逻辑综合网表（默认参数，不执行布局布线）上，全部 3 个独立异步时钟域 MUST 满足 `12.0 ns` 时钟周期静态时序收敛，且综合等效门面积 MUST 不超过 `250,000` 等效门（GE）。

## 三域时钟独立性假设 {#ENV-001}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`s_clk`、`m_clk`、`cfg_clk` 由外部环境提供且彼此完全独立异步：任意两路之间 MUST 无固定相位关系或频率倍数关系，允许各自独立频偏与周期抖动；复位释放后三路时钟 MUST 持续翻转，不出现停振。

## 外部 AXI4 协议与输入确定性假设 {#ENV-002}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

外部实例化参数 MUST 满足 `IFACE-001` 合法取值集合，突发类型仅使用 `FIXED` 与 `INCR`。外部主从代理 MUST 严格遵守标准 AXI4 `VALID` 持久性，每笔事务的实际写/读数据拍数与 `awlen`/`arlen` 严格匹配；除时钟与复位外，全部外部输入在其所属时钟域采样沿 MUST 为确定二值（无 X/Z）；`cfg_quiesce_req`（电平型，高电平持续时长任意）与 `cfg_stat_clr` MUST 在 `cfg_clk` 上升沿同步驱动。

## 复位静默与错峰释放假设 {#ENV-003}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

三路低有效复位可按任意先后顺序与任意间隔异步断言与释放，且每次断言与释放 MUST 至少被所属本地时钟的一个上升沿采样到。运行期复位断言 MUST 仅发生在桥接器无在途事务、遥测事件已报完且全部五个外部 AXI4 输入 `valid` 均为 0 的空闲静默边界；自任一域复位断言起至三域复位全部释放并均经历释放生效沿（依 `T01`）止，外部五个 AXI4 输入 `valid` 与复位域的 `cfg_stat_clr` MUST 保持为 0，复位结束后两端从空状态重新开始。

## 公平就绪与有界供给假设 {#ENV-004}
<!-- ndf: kind=constraint modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

外部环境可在任一通道施加任意时长背压。在用于活性、排空与逐笔遥测判定的公平环境下，外部驱动的 `ready` MUST 不无限期拉低，已发起事务的后续数据拍与下游读数据/写响应 MUST 均在有限本地时钟周期内供给，不发生永久停顿或饥饿；遥测事件的短时突发与平均到达率亦 MUST 处于有限可排空范围内。

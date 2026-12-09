---
doc_id: DOC-TIMING
status: active
authority: normative
owner: rtl-team
---

# 时序契约（L1）

## 三域复位即时静默与输出确定性 {#T01}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`s_rst_n`、`m_rst_n`、`cfg_rst_n` 中任一为低期间（含该域本地时钟首个上升沿到来之前，以及复位引脚拉高后、该域首个本地时钟上升沿到来之前），该域在 `IFACE-001` 中方向为 `output` 的全部端口 MUST 立即保持确定 0 且无 X/Z；复位释放生效沿为释放后的首个本地时钟上升沿。复位异步断言严格优先于本规范中的一切输出保持、静默与恢复时序义务（跨域复位边界依 `ENV-003`）。复位释放后的全部运行期间，各域 `output` 端口 MUST 均为确定二值（无 X/Z），且除异步复位断言外 MUST 仅在所属本地时钟上升沿更新、在相邻两个本地时钟上升沿之间保持稳定无毛刺。

## 三域复位任意错峰释放 {#T02}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`s_rst_n`、`m_rst_n`、`cfg_rst_n` MUST 支持以任意先后顺序与任意时间间隔释放（激励合法性依 `ENV-003`）。释放过程与释放之后 MUST 不产生伪事务、伪响应、伪事件脉冲或通道死锁，即任一方向为 `output` 的 `valid` 端口与任一遥测事件脉冲端口 MUST NOT 在无对应已成交源拍的情况下为高。

## AXI4 五通道同步握手采样 {#T03}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

本规范中，任一 AXI4 通道（AW、W、B、AR、R）的一拍成交严格定义为：在该通道所属本地时钟（`s_clk` 侧为 `s_clk`，`m_clk` 侧为 `m_clk`）上升沿当拍，该通道 `valid` 与 `ready` 同时为高。桥接器 MUST 严格按此定义采样上下游五通道的每一拍，且在任一通道任意时长的背压下 MUST 不漏采、不重复采样任何一拍。

## 输出通道持久性 {#T04}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

任一输出通道（`s_b*`、`s_r*`、`m_aw*`、`m_w*`、`m_ar*`）在 `valid` 为高而对端 `ready` 为低的每一拍，其 `valid` 与该通道全部负载及控制字段 MUST 保持严格不变，直至该拍依 `T03` 在所属本地时钟上升沿成交。

## 三域异步频率与相位无关性 {#T05}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

在 `ENV-001` 所允许的任意合法频率与相位关系下（快写慢读、慢写快读、近频偏及随机相位抖动），跨域事务与遥测事件 MUST 不出现错拍、丢拍、重拍或 X/Z 输出。

## 端到端有界延迟与活性 {#T06}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

在三域复位均已释放生效、未请求静默且外部环境满足 `ENV-004` 公平就绪与供给假设时，桥接器 MUST 满足：
1. **逐拍转发与就绪有界**：任一已按 `T03` 成交的源拍（含 `F05` 写数据先到情形在对应写地址成交后），在前序输出拍腾出目标通道后的有界目标域时钟周期内，MUST 在目标输出通道以完整一致字段展示 `valid` 为高；各桥侧输入通道在排空且允许受理时 MUST 在有界源域时钟周期内响应外部持续 `valid`。
2. **端到端无死锁完成**：任意合法 1..16 拍读写突发事务均 MUST 在有界时钟周期内无死锁、无饥饿地完成端到端转发与响应回传；写通道与读通道的互不阻塞依 `F07`。

## 遥测事件单拍时序与忙闲收敛 {#T07}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`stat_wr_done_pulse`、`stat_rd_done_pulse`、`stat_err_resp_pulse` MUST 仅在 `cfg_clk` 上升沿更新，以单个 `cfg_clk` 周期为事件单位：每个采样为高的 `cfg_clk` 周期代表恰好一个事件，连续 `k` 个高周期代表 `k` 个同类事件，同类事件 MUST 逐个报告而 MUST NOT 合并漏报（同一 `s_clk` 沿同时发生写错误与读错误时 `stat_err_resp_pulse` MUST 产生两个高周期，不限定其先后顺序），且在 `ENV-004` 约束下于有界 `cfg_clk` 周期内上报完毕。`stat_busy` MUST 反映在途事务（定义依 `F10`）的存在性：事务成为在途后于有界 `cfg_clk` 周期内置高，全部在途事务回到上游成交且无新事务进入后于有界 `cfg_clk` 周期内回落至 0；全部运行时间内 `stat_busy` 与 `stat_quiesced` MUST NOT 同时为高，且 `stat_quiesced` 置高 MUST NOT 早于 `stat_busy` 回落至 0。

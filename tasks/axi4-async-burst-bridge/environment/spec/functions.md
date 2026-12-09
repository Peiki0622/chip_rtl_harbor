---
doc_id: DOC-FUNCTIONS
status: active
authority: normative
owner: rtl-team
---

# 功能契约（L1）

## AW 写地址通道字段无损透传 {#F01}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

下游 `m_aw*` 通道成交的每一笔事务，其 `m_awid`、`m_awaddr`、`m_awlen`、`m_awsize`、`m_awburst` MUST 与上游 `s_aw*` 通道对应事务的 `s_awid`、`s_awaddr`、`s_awlen`、`s_awsize`、`s_awburst` 逐字段完全一致，且下游成交笔数与顺序 MUST 与上游受理序列一一对应。

## W 写数据通道逐拍无损透传与拍数匹配 {#F02}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

下游 `m_w*` 通道 MUST 按上游受理顺序逐拍输出与 `s_wdata`、`s_wstrb`、`s_wlast` 完全一致的 `m_wdata`、`m_wstrb`、`m_wlast`。每笔写事务在下游的成交拍数 MUST 严格等于其对应写地址事务的 `s_awlen` 加 1，且 `m_wlast` MUST 仅出现在该笔事务的最后一拍。

## AR 读地址通道字段无损透传 {#F03}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

下游 `m_ar*` 通道成交的每一笔事务，其 `m_arid`、`m_araddr`、`m_arlen`、`m_arsize`、`m_arburst` MUST 与上游 `s_ar*` 通道对应事务的 `s_arid`、`s_araddr`、`s_arlen`、`s_arsize`、`s_arburst` 逐字段完全一致，且下游成交笔数与顺序 MUST 与上游受理序列一一对应。

## R 读数据通道逐拍无损回传与拍数匹配 {#F04}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

上游 `s_r*` 通道的成交序列 MUST 与下游 `m_r*` 通道的成交序列逐拍一一对应，且每一拍的 `s_rdata`、`s_rresp`、`s_rlast` MUST 与对应的 `m_rdata`、`m_rresp`、`m_rlast` 完全一致；跨 ID 交错顺序以下游 `m_r*` 成交顺序为准，同 ID 顺序依 `F06`。每笔读事务的回传拍数 MUST 严格等于其对应 `s_arlen` 加 1，且 `s_rlast` MUST 仅出现在最后一拍。

## AW 与 W 到达顺序无关性 {#F05}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

同一笔写事务的写地址与其首拍写数据以「地址先到」、「数据先到」或「同拍到达」任一合法顺序进入上游时，该笔事务 MUST 被完整受理，且下游 `m_aw*` 与 `m_w*` 的字段与顺序 MUST 与上游受理序列一致（依 `F01`、`F02`）。

## 同 ID 严格保序与响应 ID 匹配 {#F06}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

同一 ID 的多笔写事务其 `s_b*` 响应、同一 ID 的多笔读事务其 `s_r*` 数据 MUST 严格按上游受理顺序回传。上游第 k 笔 ID 为 x 的写响应 MUST 满足 `s_bid == x` 且 `s_bresp` 等于下游对应 `m_bresp`；上游第 k 拍 ID 为 x 的读数据 MUST 满足 `s_rid == x` 且 `s_rresp` 等于下游对应 `m_rresp`；按 ID 统计的上下游响应笔数与读拍数严格相等，无丢失、无重复、无串扰。

## 读写通道独立与背压逐通道隔离 {#F07}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

读通道（AR / R）上任意时长的背压 MUST 不阻塞写通道（AW / W / B）推进；写通道上任意时长的背压 MUST 不阻塞读通道推进。

## 多在途并发事务 {#F08}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

写通道与读通道 MUST 各自支持多笔事务同时在途，并发场景下各通道的字段、顺序与拍数 MUST 仍与上游受理序列一一对应（依 `F01`–`F04`）。

## 静默请求拦截新地址请求 {#F09}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

三域复位均已释放生效期间，自 `cfg_quiesce_req` 在 `cfg_clk` 上升沿采样为高并持续为高起，`s_awready` 与 `s_arready` MUST 在有界 `s_clk` 周期内拉低并保持为低，不再受理新的写地址与读地址请求（称为地址通道封闭）。例外：若存在已在上游成交但其对应写地址尚未成交的先到写数据拍（`F05`），`s_awready` MUST 允许该笔写地址在上游成交后封闭，该笔事务其后依 `F10` 排空。

## 静默期间在途事务继续排空 {#F10}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

本规范中「在途事务」定义为：写事务自其写地址或任一拍写数据在上游成交起至其 `s_b*` 在上游成交止；读事务自其读地址在上游成交起至其 `s_rlast` 在上游成交止。地址通道封闭（依 `F09`）后，已受理写事务的剩余写数据拍 MUST 仍被完整接收并转发至下游，全部在途事务 MUST 不因静默请求出现丢拍、重拍或提前终止。

## 静默完成状态 {#F11}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

三域复位均已释放生效且 `cfg_quiesce_req` 持续为高期间，`stat_quiesced` MUST 仅在地址通道已封闭（依 `F09`）且在途事务数归零（依 `F10`）时置高：自两条件同时满足起（含请求发起时本已空闲的情形），`stat_quiesced` MUST 在有界 `cfg_clk` 周期内置高且不早于 `stat_busy` 回落至 0（依 `T07`）；两条件未同时满足期间保持为低；`cfg_quiesce_req` 持续为高期间 `stat_quiesced` MUST 保持为高。

## 静默撤销无缝恢复 {#F12}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

三域复位均已释放生效期间，`cfg_quiesce_req` 在 `cfg_clk` 上升沿采样为低并持续为低后，`stat_quiesced` MUST 在有界 `cfg_clk` 周期内回落至 0（若在地址通道封闭前即撤销，则 `stat_quiesced` 始终保持为低）。待 `cfg_quiesce_req` 与 `stat_quiesced` 均为低后，地址通道封闭解除：空闲通道的 `s_awready` / `s_arready` MUST 在有界 `s_clk` 周期内恢复为高并无缝受理新请求（已封闭后恢复受理 MUST NOT 早于 `stat_quiesced` 回落），仍在排空或受背压的通道不受静默阻塞且在通路就绪后正常受理，全部在途事务的字段、顺序与拍数不受影响（依 `F08`）。复位断言优先于静默与恢复流程（依 `T01`），三域错峰复位全部释放生效后按当前 `cfg_quiesce_req` 电平重新判定静默或恢复状态。

## 写完成与读完成事件脉冲 {#F13}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

上游每按 `T03` 成交 1 笔 `s_b*` 写响应，MUST 在 `cfg_clk` 域产生恰好一个 `stat_wr_done_pulse` 脉冲；上游每按 `T03` 成交 1 笔读尾拍（`s_rlast` 为高），MUST 在 `cfg_clk` 域产生恰好一个 `stat_rd_done_pulse` 脉冲。脉冲单拍时序与并发逐个上报依 `T07`。

## 非 OKAY 错误响应事件脉冲 {#F14}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

任意写事务的 `s_bresp != 2'b00`（以 `s_b*` 成交沿为事件发生沿），或任意读事务的至少一拍 `s_rresp != 2'b00`（无论非 OKAY 出现在哪一拍，均以该事务 `s_rlast` 尾拍成交沿为事件发生沿），该笔事务 MUST 在 `cfg_clk` 域产生恰好一个 `stat_err_resp_pulse` 脉冲；全部响应均为 `2'b00` 的事务 MUST NOT 产生该脉冲。脉冲时序与并发逐个上报依 `T07`。

## 16-bit 饱和计数 {#F15}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`stat_wr_cnt`、`stat_rd_cnt`、`stat_err_cnt` MUST 分别随对应事件脉冲在同一 `cfg_clk` 上升沿递增 1；计数值达到 `16'hFFFF` 后 MUST 保持饱和，不回绕也不溢出。

## 计数器同步优先清零 {#F16}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

`cfg_stat_clr` 为高的一拍 MUST 在 `cfg_clk` 上升沿将 `stat_wr_cnt`、`stat_rd_cnt`、`stat_err_cnt` 同步清零为 0，且清零 MUST 优先于同一上升沿的递增；清零不改变任何在途事务的字段、顺序与拍数（依 `F08`）。

---
doc_id: DOC-INTENT
status: active
authority: normative
owner: rtl-team
---

# 3 时钟域异步 AXI4 突发事务与静默排空桥接器意图

## 架构意图与异步六维度 {#INTENT-001}
<!-- ndf: kind=architecture modality=must refinement=L0 domain=core status=active -->

`axi4_async_burst_bridge` MUST 实现一个连接三个彼此完全独立异步时钟域的可综合 AXI4 全五通道（AW / W / B / AR / R）突发事务桥接器：上游从接口位于 `s_clk` 域，下游主接口位于 `m_clk` 域，静默排空控制与事务遥测位于 `cfg_clk` 域。桥接器逐字段透传 AW 与 AR 地址通道事务、逐拍透传 W 通道数据、按原事务 ID 与原突发边界回传 B 写响应与 R 读数据，并支持 `cfg_clk` 域发起的原子静默排空与事务级遥测。异步六维度如下。

- **延迟模型**：Async-CDC。`s_clk`、`m_clk`、`cfg_clk` 三者彼此完全独立异步，任意两路之间无固定相位关系与无固定频率倍数关系，并允许各自的独立频偏与周期抖动（依 `ENV-001`）。
- **握手协议**：`s_clk` 侧与 `m_clk` 侧遵循标准 AXI4 五通道 `VALID`/`READY` 同步握手（成交定义依 `T03`）；`cfg_clk` 侧提供电平型静默请求输入、单拍计数器清零输入、同步状态输出、单拍事件脉冲输出与 16-bit 饱和计数输出。
- **持久性契约**：外部主设备（`s_clk` 域）与外部从设备（`m_clk` 域）严格遵守 AXI4 `VALID` 持久性，每笔事务的突发长度字段与其实际末拍标记拍数严格匹配（依 `ENV-002`）。
- **复位策略**：三路低有效复位异步断言，以释放后该域本地时钟的首个上升沿为释放生效沿；复位有效期间该域全部受控输出为确定 0；支持三域任意先后错峰释放（依 `T01`、`T02`、`ENV-003`）。
- **危害与活性契约**：受控输出在复位释放后均为确定二值（无 X/Z），除异步复位断言外仅在所属本地时钟上升沿更新且无毛刺（依 `T01`）；跨域转发延迟有界（依 `T06`），写通道与读通道互不死锁（依 `F07`）。
- **原语边界**：纯可综合 SystemVerilog，禁用构造、跨时钟域一致性与综合门限依 `SYN-002`。

## 顶层接口契约 {#IFACE-001}
<!-- ndf: kind=requirement modality=must refinement=L1 domain=core status=active refines=INTENT-001 -->

顶层模块名 MUST 为 `axi4_async_burst_bridge`，且 MUST 暴露且仅暴露下列参数表与端口表所声明的参数与端口；端口名称、方向、位宽与时钟域归属 MUST 与下表逐项一致。位宽表达式中的 `ID_W`、`ADDR_W`、`DATA_W` 为参数表所声明的参数。

**顶层参数**

| 参数 | 默认值 | 合法取值 | 含义 |
|---|---|---|---|
| `ADDR_W` | 24 | 16 / 24 / 32 | AXI4 地址位宽（比特） |
| `DATA_W` | 32 | 16 / 32 / 64 | AXI4 数据位宽（比特，须为 8 的整数倍） |
| `ID_W` | 3 | 2 / 3 / 4 | AXI4 事务 ID 位宽（比特） |
| `FIFO_DEPTH` | 8 | 8 / 16 | 跨时钟通道容量配置参数（2 的幂）；两组合法取值下均 MUST 支持 1..16 拍突发与 `F08` 多笔在途并发 |

**端口定义（共 74 项）**

| 端口 | 方向 | 位宽（`interface.sv`） | 时钟域 | 说明 |
|---|---|---|---|---|
| `s_clk` | input | `1` | `s_clk` | 上游 AXI4 从接口异步时钟 |
| `s_rst_n` | input | `1` | `s_clk` | s_clk 域低有效复位（异步断言、随 s_clk 上升沿同步释放） |
| `m_clk` | input | `1` | `m_clk` | 下游 AXI4 主接口异步时钟 |
| `m_rst_n` | input | `1` | `m_clk` | m_clk 域低有效复位（异步断言、随 m_clk 上升沿同步释放） |
| `cfg_clk` | input | `1` | `cfg_clk` | 异步静默排空控制与事务遥测时钟 |
| `cfg_rst_n` | input | `1` | `cfg_clk` | cfg_clk 域低有效复位（异步断言、随 cfg_clk 上升沿同步释放） |
| `s_awvalid` | input | `1` | `s_clk` | 上游写地址通道有效指示（s_clk 域输入） |
| `s_awready` | output | `1` | `s_clk` | 上游写地址通道就绪指示（桥接器背压输出） |
| `s_awid` | input | `[ID_W-1:0]` | `s_clk` | 上游写地址事务 ID |
| `s_awaddr` | input | `[ADDR_W-1:0]` | `s_clk` | 上游写事务起始地址 |
| `s_awlen` | input | `[4-1:0]` | `s_clk` | 上游写突发长度字段（0..15 对应单笔 1..16 拍） |
| `s_awsize` | input | `[3-1:0]` | `s_clk` | 上游写传输位宽编码 |
| `s_awburst` | input | `[2-1:0]` | `s_clk` | 上游写突发类型（支持 FIXED 与 INCR） |
| `s_wvalid` | input | `1` | `s_clk` | 上游写数据通道有效指示（s_clk 域输入） |
| `s_wready` | output | `1` | `s_clk` | 上游写数据通道就绪指示（桥接器背压输出） |
| `s_wdata` | input | `[DATA_W-1:0]` | `s_clk` | 上游写数据 |
| `s_wstrb` | input | `[DATA_W/8-1:0]` | `s_clk` | 上游写选通（按字节有效掩码） |
| `s_wlast` | input | `1` | `s_clk` | 上游写数据末拍标记 |
| `s_bvalid` | output | `1` | `s_clk` | 上游写响应通道有效指示（s_clk 域输出） |
| `s_bready` | input | `1` | `s_clk` | 上游写响应通道就绪指示（外部背压输入） |
| `s_bid` | output | `[ID_W-1:0]` | `s_clk` | 回传至上游的写响应事务 ID |
| `s_bresp` | output | `[2-1:0]` | `s_clk` | 回传至上游的写响应状态（OKAY/EXOKAY/SLVERR/DECERR） |
| `s_arvalid` | input | `1` | `s_clk` | 上游读地址通道有效指示（s_clk 域输入） |
| `s_arready` | output | `1` | `s_clk` | 上游读地址通道就绪指示（桥接器背压输出） |
| `s_arid` | input | `[ID_W-1:0]` | `s_clk` | 上游读地址事务 ID |
| `s_araddr` | input | `[ADDR_W-1:0]` | `s_clk` | 上游读事务起始地址 |
| `s_arlen` | input | `[4-1:0]` | `s_clk` | 上游读突发长度字段（0..15 对应单笔 1..16 拍） |
| `s_arsize` | input | `[3-1:0]` | `s_clk` | 上游读传输位宽编码 |
| `s_arburst` | input | `[2-1:0]` | `s_clk` | 上游读突发类型（支持 FIXED 与 INCR） |
| `s_rvalid` | output | `1` | `s_clk` | 上游读数据通道有效指示（s_clk 域输出） |
| `s_rready` | input | `1` | `s_clk` | 上游读数据通道就绪指示（外部背压输入） |
| `s_rid` | output | `[ID_W-1:0]` | `s_clk` | 回传至上游的读数据事务 ID |
| `s_rdata` | output | `[DATA_W-1:0]` | `s_clk` | 回传至上游的读数据 |
| `s_rresp` | output | `[2-1:0]` | `s_clk` | 回传至上游的读响应状态（OKAY/EXOKAY/SLVERR/DECERR） |
| `s_rlast` | output | `1` | `s_clk` | 回传至上游的读数据末拍标记 |
| `m_awvalid` | output | `1` | `m_clk` | 下游写地址通道有效指示（m_clk 域输出） |
| `m_awready` | input | `1` | `m_clk` | 下游写地址通道就绪指示（外部背压输入） |
| `m_awid` | output | `[ID_W-1:0]` | `m_clk` | 转发至下游的写地址事务 ID |
| `m_awaddr` | output | `[ADDR_W-1:0]` | `m_clk` | 转发至下游的写事务起始地址 |
| `m_awlen` | output | `[4-1:0]` | `m_clk` | 转发至下游的写突发长度字段 |
| `m_awsize` | output | `[3-1:0]` | `m_clk` | 转发至下游的写传输位宽编码 |
| `m_awburst` | output | `[2-1:0]` | `m_clk` | 转发至下游的写突发类型 |
| `m_wvalid` | output | `1` | `m_clk` | 下游写数据通道有效指示（m_clk 域输出） |
| `m_wready` | input | `1` | `m_clk` | 下游写数据通道就绪指示（外部背压输入） |
| `m_wdata` | output | `[DATA_W-1:0]` | `m_clk` | 转发至下游的写数据 |
| `m_wstrb` | output | `[DATA_W/8-1:0]` | `m_clk` | 转发至下游的写选通 |
| `m_wlast` | output | `1` | `m_clk` | 转发至下游的写数据末拍标记 |
| `m_bvalid` | input | `1` | `m_clk` | 下游写响应通道有效指示（m_clk 域输入） |
| `m_bready` | output | `1` | `m_clk` | 下游写响应通道就绪指示（桥接器背压输出） |
| `m_bid` | input | `[ID_W-1:0]` | `m_clk` | 下游返回的写响应事务 ID |
| `m_bresp` | input | `[2-1:0]` | `m_clk` | 下游返回的写响应状态 |
| `m_arvalid` | output | `1` | `m_clk` | 下游读地址通道有效指示（m_clk 域输出） |
| `m_arready` | input | `1` | `m_clk` | 下游读地址通道就绪指示（外部背压输入） |
| `m_arid` | output | `[ID_W-1:0]` | `m_clk` | 转发至下游的读地址事务 ID |
| `m_araddr` | output | `[ADDR_W-1:0]` | `m_clk` | 转发至下游的读事务起始地址 |
| `m_arlen` | output | `[4-1:0]` | `m_clk` | 转发至下游的读突发长度字段 |
| `m_arsize` | output | `[3-1:0]` | `m_clk` | 转发至下游的读传输位宽编码 |
| `m_arburst` | output | `[2-1:0]` | `m_clk` | 转发至下游的读突发类型 |
| `m_rvalid` | input | `1` | `m_clk` | 下游读数据通道有效指示（m_clk 域输入） |
| `m_rready` | output | `1` | `m_clk` | 下游读数据通道就绪指示（桥接器背压输出） |
| `m_rid` | input | `[ID_W-1:0]` | `m_clk` | 下游返回的读数据事务 ID |
| `m_rdata` | input | `[DATA_W-1:0]` | `m_clk` | 下游返回的读数据 |
| `m_rresp` | input | `[2-1:0]` | `m_clk` | 下游返回的读响应状态 |
| `m_rlast` | input | `1` | `m_clk` | 下游返回的读数据末拍标记 |
| `cfg_quiesce_req` | input | `1` | `cfg_clk` | 异步静默排空请求（电平型；置高后停止受理新的读写地址请求并等待全部在途事务排空） |
| `cfg_stat_clr` | input | `1` | `cfg_clk` | 遥测计数器同步清零输入（置高一拍同步优先清零三个统计计数器） |
| `stat_quiesced` | output | `1` | `cfg_clk` | 静默排空完成状态（全部在途事务回到上游成交后置高） |
| `stat_busy` | output | `1` | `cfg_clk` | 桥接器在途事务忙状态指示 |
| `stat_wr_done_pulse` | output | `1` | `cfg_clk` | 写事务完成单拍脉冲（上游每成交 1 笔写响应） |
| `stat_rd_done_pulse` | output | `1` | `cfg_clk` | 读事务完成单拍脉冲（上游每成交 1 笔读尾拍） |
| `stat_err_resp_pulse` | output | `1` | `cfg_clk` | 非 OKAY 响应事务单拍错误脉冲（每笔含非 OKAY 响应的事务恰好一次） |
| `stat_wr_cnt` | output | `[16-1:0]` | `cfg_clk` | 已完成写事务 16-bit 饱和计数 |
| `stat_rd_cnt` | output | `[16-1:0]` | `cfg_clk` | 已完成读事务 16-bit 饱和计数 |
| `stat_err_cnt` | output | `[16-1:0]` | `cfg_clk` | 非 OKAY 响应事务 16-bit 饱和计数 |

**协议编码定义**

| 字段 | 位宽 | 编码 | 含义 |
|---|---|---|---|
| `s_awlen` / `m_awlen` / `s_arlen` / `m_arlen` | 4 | `0`..`15` | 该笔事务的拍数为该字段值加 1，即 1..16 拍 |
| `s_awsize` / `m_awsize` / `s_arsize` / `m_arsize` | 3 | `0`..`7` | 每拍传输字节数为 2 的该字段值次幂 |
| `s_awburst` / `m_awburst` / `s_arburst` / `m_arburst` | 2 | `2'b00` = FIXED，`2'b01` = INCR | 本规范仅要求 FIXED 与 INCR 两种突发类型；`2'b10` 与 `2'b11` 为保留编码，桥接器不对其作语义解释 |
| `s_bresp` / `m_bresp` / `s_rresp` / `m_rresp` | 2 | `2'b00` = OKAY，`2'b01` = EXOKAY，`2'b10` = SLVERR，`2'b11` = DECERR | 响应状态；仅 `2'b00` 为 OKAY，其余均为非 OKAY |
| `s_wstrb` / `m_wstrb` | `DATA_W/8` | 按位 | 写选通，每比特对应写数据的一个字节 |
| `s_wlast` / `m_wlast` / `s_rlast` / `m_rlast` | 1 | `0` / `1` | 末拍标记，为 `1` 表示该拍为所属事务的最后一拍 |
| `cfg_quiesce_req` | 1 | 电平 | 静默排空请求，保持为高期间持续请求静默 |
| `cfg_stat_clr` | 1 | 单拍 | 遥测计数器清零 |
